"""Genre and mood tags. Names are unique regardless of case."""

import streamlit as st
from psycopg.errors import UniqueViolation

from db.connection import Row, execute, fetch_all, fetch_one, transaction

# From the Song Bank sheet, cleaned up. Only used while the tags table is empty.
STARTER_TAGS = [
    "Bouncy", "Breezy", "Bright", "Coldplay", "Cute", "Dance", "Dark", "Deep", "Dreamy",
    "Experimental", "Flirt", "Folk", "Fusion", "Ghazal", "Grand", "Haunting", "Indian",
    "Intense", "Jibonmukhi", "Lo-Fi", "Melancholy", "Motivational", "Pop", "Punjabi Essence",
    "Quirky", "Rock", "Romantic", "Royal", "Rugged", "Sad", "Seductive", "Sufi Rock",
    "Techno", "Trance", "Unplugged", "Uplifting", "Waltz",
]


@st.cache_resource(show_spinner=False)
def ensure_starter_tags() -> None:
    execute(
        """
        INSERT INTO tags (name)
        SELECT unnest(%s::text[])
        WHERE NOT EXISTS (SELECT 1 FROM tags)
        ON CONFLICT DO NOTHING
        """,
        (STARTER_TAGS,),
    )


def _clean(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise ValueError("Tag name can't be empty.")
    return name


def list_tags() -> list[Row]:
    """All tags with how many songs use each."""
    return fetch_all(
        """
        SELECT t.id, t.name, count(st.song_id) AS song_count
        FROM tags t
        LEFT JOIN song_tags st ON st.tag_id = t.id
        GROUP BY t.id
        ORDER BY lower(t.name)
        """,
        cache=True,
    )


def get_or_create_tag(name: str) -> int:
    """Return the id of this tag, creating it if needed. 'lo-fi' finds 'Lo-Fi'."""
    row = fetch_one(
        """
        INSERT INTO tags (name) VALUES (%s)
        ON CONFLICT ((lower(btrim(name)))) DO UPDATE SET name = tags.name
        RETURNING id
        """,
        (_clean(name),),
    )
    return row["id"]


def rename_tag(tag_id: int, new_name: str) -> None:
    try:
        execute("UPDATE tags SET name = %s WHERE id = %s", (_clean(new_name), tag_id))
    except UniqueViolation as exc:
        raise ValueError("A tag with that name already exists. Merge them instead.") from exc


def merge_tags(source_id: int, target_id: int) -> None:
    """Move every song from source to target, then delete source."""
    if source_id == target_id:
        raise ValueError("Pick two different tags to merge.")
    with transaction() as conn:
        if not conn.execute("SELECT 1 FROM tags WHERE id = %s", (target_id,)).fetchone():
            raise ValueError("The tag you're merging into no longer exists.")
        conn.execute(
            """
            INSERT INTO song_tags (song_id, tag_id)
            SELECT song_id, %s FROM song_tags WHERE tag_id = %s
            ON CONFLICT DO NOTHING
            """,
            (target_id, source_id),
        )
        conn.execute("DELETE FROM tags WHERE id = %s", (source_id,))


def delete_tag(tag_id: int) -> None:
    """Removes the tag from all songs. The songs themselves are untouched."""
    execute("DELETE FROM tags WHERE id = %s", (tag_id,))
