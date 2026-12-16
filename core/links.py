"""Listening links for released songs: validation, thumbnails and the buttons."""

import json
import re
import time
from collections.abc import Mapping
from html import escape
from typing import Any
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

import streamlit as st

# column: (label, icon, allowed domains, placeholder)
LINKS = {
    "youtube_url": ("YouTube", ":material/smart_display:", ("youtube.com", "youtu.be"),
                    "https://youtu.be/..."),
    "ytmusic_url": ("YT Music", ":material/play_circle:", ("music.youtube.com", "youtu.be"),
                    "https://music.youtube.com/watch?v=..."),
    "spotify_url": ("Spotify", ":material/graphic_eq:", ("spotify.com", "spotify.link"),
                    "https://open.spotify.com/track/..."),
}


def clean(field: str, value: str | None) -> str | None:
    """The link ready to store, None if left empty. Raises ValueError if it's the wrong site."""
    value = (value or "").strip()
    if not value:
        return None
    if "://" not in value:
        value = "https://" + value
    label, _, domains, _ = LINKS[field]
    url = urlparse(value)
    host = (url.hostname or "").lower()
    if url.scheme not in ("http", "https") or not any(
        host == d or host.endswith("." + d) for d in domains
    ):
        raise ValueError(f"That doesn't look like a {label} link. Check the {label} box.")
    return value


def _youtube_id(value: str | None) -> str | None:
    if not value:
        return None
    url = urlparse(value)
    if (url.hostname or "").lower() == "youtu.be":
        found = url.path.strip("/")
    elif url.path.startswith(("/shorts/", "/live/", "/embed/")):
        found = url.path.split("/")[2]
    else:
        found = parse_qs(url.query).get("v", [""])[0]
    return found if re.fullmatch(r"[\w-]{11}", found) else None


_spotify_art: dict[str, tuple[str | None, float]] = {}


def _spotify_thumbnail(value: str) -> str | None:
    cached = _spotify_art.get(value)
    if cached and (cached[0] or time.monotonic() - cached[1] < 600):
        return cached[0]
    art = None
    try:
        req = Request("https://open.spotify.com/oembed?url=" + quote(value, safe=""),
                      headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=3) as resp:
            art = json.load(resp).get("thumbnail_url")
    except (OSError, ValueError):
        pass  # no picture is fine; tried again in 10 minutes
    _spotify_art[value] = (art, time.monotonic())
    return art


def thumbnail_html(row: Mapping[str, Any]) -> str:
    """Cover art for a song with links, or '' if there is none."""
    video = _youtube_id(row.get("youtube_url")) or _youtube_id(row.get("ytmusic_url"))
    if video:
        src, width = f"https://i.ytimg.com/vi/{video}/mqdefault.jpg", 128
    elif row.get("spotify_url") and (src := _spotify_thumbnail(row["spotify_url"])):
        width = 72
    else:
        return ""
    return (f'<div class="ssmw-thumb" style="width:{width}px;height:72px;flex:none;border-radius:10px;'
            f'background:#141414 center/cover no-repeat url(&quot;{escape(src)}&quot;)"></div>')


def with_thumbnail(row: Mapping[str, Any], inner: str) -> str:
    art = thumbnail_html(row)
    if not art:
        return inner
    return (f'<div style="display:flex;gap:14px;align-items:flex-start">{art}'
            f'<div style="min-width:0">{inner}</div></div>')


def buttons(row: Mapping[str, Any]) -> None:
    present = [(f, spec) for f, spec in LINKS.items() if row.get(f)]
    if not present:
        return
    with st.container(horizontal=True):
        for field, (label, icon, _, _) in present:
            st.link_button(label, row[field], icon=icon)