"""Everything that reads or writes songs and their MP3s."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from io import BytesIO
from typing import Any

from mutagen import MutagenError
from mutagen.mp3 import MP3
import streamlit as st
from psycopg import Connection, sql

from db import audio_cache
from db.connection import Row, execute, fetch_all, fetch_one, transaction


@dataclass(frozen=True)
class Status:
    label: str
    color: str


STATUSES: dict[str, Status] = {
    "DROPPED": Status("Dropped", "#E5484D"),
    "WIP": Status("WIP", "#D9580D"),
    "DONE_L1": Status("Done - L1", "#F59E42"),
    "DONE_L2": Status("Done - L2", "#F2C94C"),
    "RELEASED": Status("Released", "#3FB950"),
}

EDITABLE_FIELDS = (
    "title", "status", "musical_key", "tempo", "time_signature",
    "composer", "singers", "lyricist", "music_arranger", "music_producer",
    "recording_engineer", "mix_master_engineer",
    "music_label", "production_house", "release_date", "release_note",
    "lyrics", "comments", "pitchable",
    "youtube_url", "ytmusic_url", "spotify_url", "vocal_type",
    "created_at", "updated_at",
)

VOICES = ("Male", "Female", "Duet")
TIME_SIGNATURES = ("3/4", "4/4", "6/8", "7/8")

@st.cache_resource(show_spinner=False)
def ensure_columns() -> None:
    """Adds columns introduced after the database was first created."""
    execute(
        """
        ALTER TABLE songs
            ADD COLUMN IF NOT EXISTS youtube_url TEXT,
            ADD COLUMN IF NOT EXISTS ytmusic_url TEXT,
            ADD COLUMN IF NOT EXISTS spotify_url TEXT,
            ADD COLUMN IF NOT EXISTS vocal_type TEXT
        """
    )
    execute("ALTER TABLE setlists ADD COLUMN IF NOT EXISTS custom_order BOOLEAN NOT NULL DEFAULT false")


MAX_MP3_BYTES = 30 * 1024 * 1024


@dataclass(frozen=True)
class AudioFile:
    filename: str
    data: bytes
    duration_sec: float


def read_mp3(filename: str, data: bytes) -> AudioFile:
    """Validate an upload. Raises ValueError with a message safe to show in the UI."""
    if len(data) > MAX_MP3_BYTES:
        raise ValueError("That file is over 30 MB.")
    try:
        info = MP3(BytesIO(data)).info
    except MutagenError as exc:
        raise ValueError("That file isn't a valid MP3.") from exc
    if info.sketchy or not info.length:
        raise ValueError("That file isn't a valid MP3.")
    return AudioFile(filename, data, float(info.length))


def _clean(fields: Mapping[str, Any]) -> dict[str, Any]:
    unknown = set(fields) - set(EDITABLE_FIELDS)
    if unknown:
        raise ValueError(f"Unknown song fields: {', '.join(sorted(unknown))}")
    cleaned = {
        k: (v.strip() or None) if isinstance(v, str) else v for k, v in fields.items()
    }
    if "title" in cleaned and not cleaned["title"]:
        raise ValueError("Song title can't be empty.")
    if "composer" in cleaned and cleaned["composer"] is None:
        cleaned["composer"] = ""
    return cleaned


def _set_tags(conn: Connection, song_id: int, tag_ids: Iterable[int]) -> None:
    conn.execute("DELETE FROM song_tags WHERE song_id = %s", (song_id,))
    conn.execute(
        "INSERT INTO song_tags (song_id, tag_id) SELECT %s, unnest(%s::bigint[])",
        (song_id, list(set(tag_ids))),
    )


def _set_audio(conn: Connection, song_id: int, audio: AudioFile) -> None:
    conn.execute(
        """
        INSERT INTO song_audio (song_id, filename, size_bytes, duration_sec, data)
        VALUES (%s, %s, %s, %s, %b)
        ON CONFLICT (song_id) DO UPDATE SET
            filename = EXCLUDED.filename,
            size_bytes = EXCLUDED.size_bytes,
            duration_sec = EXCLUDED.duration_sec,
            data = EXCLUDED.data,
            uploaded_at = now()
        """,
        (song_id, audio.filename, len(audio.data), audio.duration_sec, audio.data),
    )


def list_songs(
    query: str = "",
    tag_ids: Iterable[int] = (),
    match_all_tags: bool = False,
    statuses: Iterable[str] = (),
    musical_key: str | None = None,
    singer: str | None = None,
    pitch_mode: bool = False,
    tempo_min: int | None = None,
    tempo_max: int | None = None,
    voices: Iterable[str] = (),
    time_signature: str | None = None,
) -> list[Row]:
    """Songs with their tags and audio info, never the MP3 bytes."""
    where: list[str] = []
    params: dict[str, Any] = {}
    join, order = "", "s.created_at DESC, s.id DESC"  # latest first, search results too

    if query.strip():
        join = "JOIN search_songs(%(query)s) r ON r.song_id = s.id"
        params["query"] = query

    tags = list(set(tag_ids))
    if tags:
        params["tags"] = tags
        matched = """(SELECT count(*) FROM song_tags x
                      WHERE x.song_id = s.id AND x.tag_id = ANY(%(tags)s))"""
        if match_all_tags:
            where.append(f"{matched} = %(tag_count)s")
            params["tag_count"] = len(tags)
        else:
            where.append(f"{matched} > 0")

    if statuses := list(statuses):
        where.append("s.status = ANY(%(statuses)s)")
        params["statuses"] = statuses
    if musical_key:
        where.append("s.musical_key = %(musical_key)s")
        params["musical_key"] = musical_key
    if singer:
        where.append("strpos(lower(s.singers), lower(%(singer)s)) > 0")
        params["singer"] = singer
    if tempo_min is not None:
        where.append("s.tempo >= %(tempo_min)s")
        params["tempo_min"] = tempo_min
    if tempo_max is not None:
        where.append("s.tempo <= %(tempo_max)s")
        params["tempo_max"] = tempo_max
    if voices := list(voices):
        where.append("s.vocal_type = ANY(%(voices)s)")
        params["voices"] = voices
    if time_signature:
        where.append("s.time_signature = %(time_signature)s")
        params["time_signature"] = time_signature
    if pitch_mode:
        where.append("s.pitchable AND s.status NOT IN ('WIP', 'DROPPED')")

    return fetch_all(
        f"""
        SELECT s.*,
               a.song_id IS NOT NULL AS has_audio,
               a.duration_sec,
               ARRAY(SELECT t.name FROM song_tags st JOIN tags t ON t.id = st.tag_id
                     WHERE st.song_id = s.id ORDER BY lower(t.name)) AS tags,
               ARRAY(SELECT st.tag_id FROM song_tags st
                     WHERE st.song_id = s.id) AS tag_ids
        FROM songs s
        {join}
        LEFT JOIN song_audio a ON a.song_id = s.id
        {"WHERE " + " AND ".join(where) if where else ""}
        ORDER BY {order}
        """,
        params,
        cache=True,
    )


def get_song(song_id: int) -> Row | None:
    return fetch_one(
        """
        SELECT s.*,
               a.song_id IS NOT NULL AS has_audio,
               a.filename, a.size_bytes, a.duration_sec,
               ARRAY(SELECT t.name FROM song_tags st JOIN tags t ON t.id = st.tag_id
                     WHERE st.song_id = s.id ORDER BY lower(t.name)) AS tags,
               ARRAY(SELECT st.tag_id FROM song_tags st
                     WHERE st.song_id = s.id) AS tag_ids
        FROM songs s
        LEFT JOIN song_audio a ON a.song_id = s.id
        WHERE s.id = %s
        """,
        (song_id,),
        cache=True,
    )


def create_song(
    fields: Mapping[str, Any],
    tag_ids: Iterable[int] = (),
    audio: AudioFile | None = None,
) -> int:
    data = _clean(fields)
    if not data.get("title"):
        raise ValueError("Song title can't be empty.")
    if data.get("created_at") and not data.get("updated_at"):
        data["updated_at"] = data["created_at"]  # a back-dated song starts out un-edited
    query = sql.SQL("INSERT INTO songs ({}) VALUES ({}) RETURNING id").format(
        sql.SQL(", ").join(map(sql.Identifier, data)),
        sql.SQL(", ").join(map(sql.Placeholder, data)),
    )
    with transaction() as conn:
        song_id = conn.execute(query, data).fetchone()["id"]
        _set_tags(conn, song_id, tag_ids)
        if audio:
            _set_audio(conn, song_id, audio)
    return song_id


def update_song(
    song_id: int,
    fields: Mapping[str, Any],
    tag_ids: Iterable[int] | None = None,
    audio: AudioFile | None = None,
) -> None:
    """Update only what is passed. tag_ids=None leaves tags alone; [] clears them."""
    data = _clean(fields)
    # Dates go in a second statement: the touch trigger would overwrite updated_at in the first.
    dates = {k: data.pop(k) for k in ("created_at", "updated_at") if data.get(k)}
    data.pop("created_at", None), data.pop("updated_at", None)
    with transaction() as conn:
        if data:
            query = sql.SQL("UPDATE songs SET {} WHERE id = {}").format(
                sql.SQL(", ").join(
                    sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k))
                    for k in data
                ),
                sql.Placeholder("_id"),
            )
            conn.execute(query, {**data, "_id": song_id})
        if dates:
            conn.execute(sql.SQL("UPDATE songs SET {} WHERE id = {}").format(
                sql.SQL(", ").join(
                    sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k))
                    for k in dates),
                sql.Placeholder("_id")), {**dates, "_id": song_id})
        if tag_ids is not None:
            _set_tags(conn, song_id, tag_ids)
        if audio:
            _set_audio(conn, song_id, audio)


def delete_song(song_id: int) -> None:
    execute("DELETE FROM songs WHERE id = %s", (song_id,))


def get_audio(song_id: int) -> bytes | None:
    return audio_cache.get(song_id)


def delete_audio(song_id: int) -> None:
    execute("DELETE FROM song_audio WHERE song_id = %s", (song_id,))


def mark_setlist_reordered(setlist_id: int) -> None:
    """From now on this setlist keeps its hand-made order instead of latest first."""
    execute("UPDATE setlists SET custom_order = true WHERE id = %s", (setlist_id,))


def set_my_reaction(song_id: int, reaction: int) -> None:
    """1 = like, -1 = dislike, 0 = clear."""
    execute("UPDATE songs SET my_reaction = %s WHERE id = %s", (reaction, song_id))


def used_keys() -> list[str]:
    rows = fetch_all(
        "SELECT DISTINCT musical_key FROM songs WHERE musical_key IS NOT NULL ORDER BY 1",
        cache=True,
    )
    return [r["musical_key"] for r in rows]


def used_time_signatures() -> list[str]:
    rows = fetch_all(
        "SELECT DISTINCT time_signature FROM songs WHERE time_signature IS NOT NULL",
        cache=True,
    )
    order = {t: i for i, t in enumerate(TIME_SIGNATURES)}
    return sorted((r["time_signature"] for r in rows), key=lambda t: (order.get(t, len(order)), t))


def storage_used_bytes() -> int:
    return fetch_one("SELECT pg_database_size(current_database()) AS n")["n"]