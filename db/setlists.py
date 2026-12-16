"""Setlists (client playlists) and the order of songs inside them."""

from collections.abc import Iterable, Sequence

from db.connection import Row, execute, fetch_all, fetch_one, transaction


def _clean(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError("Setlist name can't be empty.")
    return name


def list_setlists() -> list[Row]:
    return fetch_all(
        """
        SELECT sl.*,
               (SELECT count(*) FROM setlist_songs x WHERE x.setlist_id = sl.id) AS song_count
        FROM setlists sl
        ORDER BY sl.updated_at DESC
        """
    )


def get_setlist(setlist_id: int) -> Row | None:
    return fetch_one("SELECT * FROM setlists WHERE id = %s", (setlist_id,))


def create_setlist(name: str, notes: str | None = None) -> int:
    row = fetch_one(
        "INSERT INTO setlists (name, notes) VALUES (%s, %s) RETURNING id",
        (_clean(name), (notes or "").strip() or None),
    )
    return row["id"]


def update_setlist(setlist_id: int, name: str, notes: str | None) -> None:
    execute(
        "UPDATE setlists SET name = %s, notes = %s WHERE id = %s",
        (_clean(name), (notes or "").strip() or None, setlist_id),
    )


def delete_setlist(setlist_id: int) -> None:
    """Also deletes its client links and their feedback. Confirm in the UI first."""
    execute("DELETE FROM setlists WHERE id = %s", (setlist_id,))


def setlist_songs(setlist_id: int) -> list[Row]:
    return fetch_all(
        """
        SELECT s.*, ss.position,
               a.song_id IS NOT NULL AS has_audio,
               a.duration_sec,
               ARRAY(SELECT t.name FROM song_tags st JOIN tags t ON t.id = st.tag_id
                     WHERE st.song_id = s.id ORDER BY lower(t.name)) AS tags
        FROM setlist_songs ss
        JOIN songs s ON s.id = ss.song_id
        LEFT JOIN song_audio a ON a.song_id = s.id
        WHERE ss.setlist_id = %s
        ORDER BY ss.position, s.id
        """,
        (setlist_id,),
    )


def add_songs(setlist_id: int, song_ids: Iterable[int]) -> None:
    """Append songs in the given order. Songs already in the setlist are skipped."""
    ids = list(dict.fromkeys(song_ids))
    with transaction() as conn:
        conn.execute("SELECT 1 FROM setlists WHERE id = %s FOR UPDATE", (setlist_id,))
        conn.execute(
            """
            INSERT INTO setlist_songs (setlist_id, song_id, position)
            SELECT %(sl)s, n.id,
                   n.ord + coalesce((SELECT max(position) FROM setlist_songs
                                     WHERE setlist_id = %(sl)s), 0)
            FROM unnest(%(ids)s::bigint[]) WITH ORDINALITY AS n(id, ord)
            ON CONFLICT DO NOTHING
            """,
            {"sl": setlist_id, "ids": ids},
        )
        conn.execute("UPDATE setlists SET updated_at = now() WHERE id = %s", (setlist_id,))


def remove_song(setlist_id: int, song_id: int) -> None:
    with transaction() as conn:
        conn.execute(
            "DELETE FROM setlist_songs WHERE setlist_id = %s AND song_id = %s",
            (setlist_id, song_id),
        )
        conn.execute("UPDATE setlists SET updated_at = now() WHERE id = %s", (setlist_id,))


def reorder_songs(setlist_id: int, ordered_song_ids: Sequence[int]) -> None:
    with transaction() as conn:
        conn.execute(
            """
            UPDATE setlist_songs ss SET position = n.ord
            FROM unnest(%s::bigint[]) WITH ORDINALITY AS n(id, ord)
            WHERE ss.setlist_id = %s AND ss.song_id = n.id
            """,
            (list(ordered_song_ids), setlist_id),
        )
        conn.execute("UPDATE setlists SET updated_at = now() WHERE id = %s", (setlist_id,))