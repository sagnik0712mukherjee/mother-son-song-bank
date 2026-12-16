"""Client share links, and the likes, dislikes and comments that come back.

Every client-facing function takes the link token and re-checks it: the link
must be live and the song must belong to it. Never pass client requests to
songs.py directly, since those functions can see the whole library.
"""

import secrets
from datetime import datetime
from urllib.parse import urlencode

import streamlit as st

from db import audio_cache
from db.connection import fetch_bytes
from db.connection import Row, execute, fetch_all, fetch_one

MAX_COMMENT_LENGTH = 2000
MAX_COMMENTS_PER_LINK = 500

# Song ids a live link is allowed to touch. Dropped songs are never shared.
_ALLOWED = """
    SELECT s.id AS song_id, l.id AS link_id, l.show_lyrics,
           coalesce(ss.position, 0) AS position
    FROM share_links l
    LEFT JOIN setlist_songs ss ON ss.setlist_id = l.setlist_id
    JOIN songs s ON s.id = coalesce(l.song_id, ss.song_id)
    WHERE l.token = %(token)s
      AND l.revoked_at IS NULL
      AND (l.expires_at IS NULL OR l.expires_at > now())
      AND s.status <> 'DROPPED'
"""


# ---------- Owner side ----------

def create_link(
    client_name: str,
    *,
    setlist_id: int | None = None,
    song_id: int | None = None,
    show_lyrics: bool = False,
    expires_at: datetime | None = None,
) -> str:
    """Create a link for one setlist OR one song. Returns the token."""
    if (setlist_id is None) == (song_id is None):
        raise ValueError("A link needs exactly one setlist or one song.")
    if not client_name.strip():
        raise ValueError("Enter the client's name.")
    token = secrets.token_urlsafe(32)
    execute(
        """
        INSERT INTO share_links (token, setlist_id, song_id, client_name, show_lyrics, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (token, setlist_id, song_id, client_name.strip(), show_lyrics, expires_at),
    )
    return token


def link_url(token: str) -> str:
    base = st.secrets["app"]["base_url"].rstrip("/")
    return f"{base}/?{urlencode({'share': token})}"


def list_links(*, setlist_id: int | None = None, song_id: int | None = None) -> list[Row]:
    if (setlist_id is None) == (song_id is None):
        raise ValueError("Pass exactly one of setlist_id or song_id.")
    column = "setlist_id" if setlist_id is not None else "song_id"
    return fetch_all(
        f"""
        SELECT *,
               revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now()) AS is_live
        FROM share_links
        WHERE {column} = %s
        ORDER BY created_at DESC
        """,
        (setlist_id if setlist_id is not None else song_id,),
    )


def revoke_link(link_id: int) -> None:
    execute("UPDATE share_links SET revoked_at = now() WHERE id = %s", (link_id,))


def restore_link(link_id: int) -> None:
    execute("UPDATE share_links SET revoked_at = NULL WHERE id = %s", (link_id,))


def feedback(*, setlist_id: int | None = None, song_id: int | None = None) -> list[Row]:
    """All reactions and comments for a setlist's links or a song's links, newest first."""
    if (setlist_id is None) == (song_id is None):
        raise ValueError("Pass exactly one of setlist_id or song_id.")
    column = "setlist_id" if setlist_id is not None else "song_id"
    return fetch_all(
        f"""
        SELECT l.client_name, s.title, f.song_id, f.reaction, f.body, f.at
        FROM (
            SELECT link_id, song_id, reaction, NULL::text AS body, updated_at AS at
            FROM client_reactions
            UNION ALL
            SELECT link_id, song_id, NULL, body, created_at
            FROM client_comments
        ) f
        JOIN share_links l ON l.id = f.link_id
        JOIN songs s ON s.id = f.song_id
        WHERE l.{column} = %s
        ORDER BY f.at DESC
        """,
        (setlist_id if setlist_id is not None else song_id,),
        cache=True,
    )


# ---------- Client side ----------

def open_link(token: str) -> Row | None:
    """Link header for the client page, or None if invalid, revoked or expired."""
    return fetch_one(
        """
        SELECT l.client_name, l.show_lyrics, sl.name AS setlist_name
        FROM share_links l
        LEFT JOIN setlists sl ON sl.id = l.setlist_id
        WHERE l.token = %s
          AND l.revoked_at IS NULL
          AND (l.expires_at IS NULL OR l.expires_at > now())
        """,
        (token,),
    )


def shared_songs(token: str) -> list[Row]:
    """Only client-safe fields. No private comments, status or other credits."""
    return fetch_all(
        f"""
        SELECT s.id, s.title, s.singers, s.composer, s.tempo, s.created_at, a.duration_sec,
               a.song_id IS NOT NULL AS has_audio,
               CASE WHEN x.show_lyrics THEN s.lyrics END AS lyrics,
               CASE WHEN x.show_lyrics THEN s.lyricist END AS lyricist,
               coalesce(r.reaction, 0) AS reaction,
               ARRAY(SELECT c.body FROM client_comments c
                     WHERE c.link_id = x.link_id AND c.song_id = s.id
                     ORDER BY c.created_at) AS comments
        FROM ({_ALLOWED}) x
        JOIN songs s ON s.id = x.song_id
        LEFT JOIN song_audio a ON a.song_id = s.id
        LEFT JOIN client_reactions r ON r.link_id = x.link_id AND r.song_id = s.id
        ORDER BY CASE WHEN (SELECT sl.custom_order FROM share_links l
                            JOIN setlists sl ON sl.id = l.setlist_id
                            WHERE l.token = %(token)s) THEN x.position END,
                 s.created_at DESC, s.id DESC
        """,
        {"token": token},
    )


def shared_audio(token: str, song_id: int) -> bytes | None:
    params = {"token": token, "song_id": song_id}
    allowed = fetch_one(  # checked against the link on every request, cached file or not
        f"""
        SELECT a.uploaded_at
        FROM ({_ALLOWED}) x
        JOIN song_audio a ON a.song_id = x.song_id
        WHERE x.song_id = %(song_id)s
        """,
        params,
    )
    if allowed is None:
        return None
    return audio_cache.load(song_id, allowed["uploaded_at"], lambda: fetch_bytes(
        f"""
        SELECT a.data
        FROM ({_ALLOWED}) x
        JOIN song_audio a ON a.song_id = x.song_id
        WHERE x.song_id = %(song_id)s
        """,
        params,
    ))


def set_client_reaction(token: str, song_id: int, reaction: int) -> bool:
    """1 = like, -1 = dislike, 0 = clear. Returns False if the link doesn't allow it."""
    if reaction not in (-1, 0, 1):
        raise ValueError("Reaction must be -1, 0 or 1.")
    params = {"token": token, "song_id": song_id, "reaction": reaction}
    if reaction == 0:
        query = f"""
            DELETE FROM client_reactions r
            USING ({_ALLOWED}) x
            WHERE x.song_id = %(song_id)s
              AND r.link_id = x.link_id AND r.song_id = x.song_id
        """
        return execute(query, params) > 0
    query = f"""
        INSERT INTO client_reactions (link_id, song_id, reaction)
        SELECT x.link_id, x.song_id, %(reaction)s
        FROM ({_ALLOWED}) x
        WHERE x.song_id = %(song_id)s
        ON CONFLICT (link_id, song_id)
        DO UPDATE SET reaction = EXCLUDED.reaction, updated_at = now()
    """
    return execute(query, params) > 0


def add_client_comment(token: str, song_id: int, body: str) -> bool:
    body = body.strip()
    if not body:
        raise ValueError("Write something first.")
    if len(body) > MAX_COMMENT_LENGTH:
        raise ValueError(f"Keep it under {MAX_COMMENT_LENGTH} characters.")
    query = f"""
        INSERT INTO client_comments (link_id, song_id, body)
        SELECT x.link_id, x.song_id, %(body)s
        FROM ({_ALLOWED}) x
        WHERE x.song_id = %(song_id)s
          AND (SELECT count(*) FROM client_comments c WHERE c.link_id = x.link_id) < %(cap)s
    """
    params = {"token": token, "song_id": song_id, "body": body, "cap": MAX_COMMENTS_PER_LINK}
    return execute(query, params) > 0