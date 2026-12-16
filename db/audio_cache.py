"""Keeps MP3s on disk, so each one is downloaded from Neon once and not on every first play.

Files are named <song id>-<upload time>.mp3: replacing a song's MP3 changes the name,
so an old copy can never be played by mistake. The folder is safe to delete any time.
"""

import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from db.connection import fetch_all, fetch_bytes

DIR = Path(__file__).resolve().parents[1] / ".audio_cache"
MAX_WARM_BYTES = 300 * 1024 * 1024
_WARM_EVERY = 60  # seconds between checks for songs that aren't on disk yet

_guard = threading.Lock()
_locks: dict[int, threading.Lock] = {}
_warming = False
_warmed_at = float("-inf")


def _path(song_id: int, uploaded_at: datetime) -> Path:
    return DIR / f"{song_id}-{int(uploaded_at.timestamp() * 1_000_000)}.mp3"


def load(song_id: int, uploaded_at: datetime, fetch: Callable[[], bytes | None]) -> bytes | None:
    """The MP3 from disk, or from fetch() (and then saved to disk)."""
    with _guard:
        lock = _locks.setdefault(song_id, threading.Lock())
    with lock:  # a tap on a song that is already downloading waits for that download
        path = _path(song_id, uploaded_at)
        try:
            return path.read_bytes()
        except OSError:
            pass
        data = fetch()
        if data:
            try:
                DIR.mkdir(exist_ok=True)
                part = path.with_name(f"part.{path.name}")
                part.write_bytes(data)
                os.replace(part, path)
                for old in DIR.glob(f"{song_id}-*.mp3"):
                    if old != path:
                        old.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).warning("Could not cache MP3 for song %s", song_id)
        return data


def get(song_id: int) -> bytes | None:
    """A song's MP3, for the owner. Client links go through db/shares.py instead."""
    rows = fetch_all("SELECT song_id, uploaded_at FROM song_audio", cache=True)
    uploaded_at = next((r["uploaded_at"] for r in rows if r["song_id"] == song_id), None)
    if uploaded_at is None:
        return None
    return load(song_id, uploaded_at, lambda: fetch_bytes(
        "SELECT data FROM song_audio WHERE song_id = %s", (song_id,)))


def _warm() -> None:
    global _warming, _warmed_at
    try:
        rows = fetch_all(
            """
            SELECT a.song_id, a.uploaded_at, a.size_bytes
            FROM song_audio a JOIN songs s ON s.id = a.song_id
            ORDER BY s.status = 'DROPPED', s.updated_at DESC
            """
        )
        keep = {_path(r["song_id"], r["uploaded_at"]) for r in rows}
        total = 0
        for r in rows:
            total += r["size_bytes"]
            if total > MAX_WARM_BYTES:
                break
            if not _path(r["song_id"], r["uploaded_at"]).exists():
                get(r["song_id"])
        ids = {r["song_id"] for r in rows}
        for f in DIR.glob("[0-9]*-*.mp3"):  # songs that were deleted
            if f not in keep and int(f.name.split("-")[0]) not in ids:
                f.unlink(missing_ok=True)
    except Exception:
        logging.getLogger(__name__).exception("Background MP3 download stopped")
    finally:
        with _guard:
            _warming, _warmed_at = False, time.monotonic()


def warm() -> None:
    """Start downloading whatever isn't on disk yet, in the background. Cheap to call often."""
    global _warming
    with _guard:
        if _warming or time.monotonic() - _warmed_at < _WARM_EVERY:
            return
        _warming = True
    threading.Thread(target=_warm, name="mp3-warm", daemon=True).start()