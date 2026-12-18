"""Small pieces shared by all the views: navigation, badges, dialogs."""

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html import escape
from inspect import signature
from pathlib import Path
from typing import Any
from urllib.parse import quote

import streamlit as st

from components.player import player
from core import auth, links
from db import setlists as setlists_db
from db import shares, songs
from db.connection import Row
from db.songs import STATUSES

LOGO = Path(__file__).resolve().parents[1] / "assets" / "logo.png"


def go(page: str, **state: Any) -> None:
    """Switch screens. Use as an on_click callback."""
    st.session_state.page = page
    st.session_state.update(state)


def edit_song(song_id: int | None) -> None:
    st.session_state.form_nonce = st.session_state.get("form_nonce", 0) + 1
    go("song_form", editing=song_id, return_to=st.session_state.get("page", "library"))


def flash(message: str) -> None:
    st.session_state.flash = message


def show_flash() -> None:
    if message := st.session_state.pop("flash", None):
        st.toast(message)


def badge(status: str) -> str:
    s = STATUSES[status]
    return (
        f'<span style="background:{s.color}22;color:{s.color};border:1px solid {s.color}66;'
        f'border-radius:999px;padding:2px 10px;font-size:12px;white-space:nowrap">'
        f"{escape(s.label)}</span>"
    )


def song_info(row: Row) -> str:
    """Voice, time signature, key and tempo badges to sit next to a song's status. Blank ones are left out."""
    items = (row.get("vocal_type"), row.get("time_signature"), row.get("musical_key"),
             f"{row['tempo']} BPM" if row.get("tempo") else None)
    return "".join(
        ' <span style="display:inline-block;border:1px solid #3A3A3A;color:#D4D4D4;'
        'border-radius:999px;padding:2px 10px;font-size:12px;line-height:1.4;white-space:nowrap;'
        f'vertical-align:middle;margin:2px 0">{escape(str(x))}</span>'
        for x in items
        if x
    )


_IST = timezone(timedelta(hours=5, minutes=30))


def with_dates(row: Row, body: str) -> str:
    """body with the song's dates beside it: created, plus updated or (once released) released."""
    if st.session_state.get("pitch_mode"):
        return body
    def day(value: date) -> str:
        if isinstance(value, datetime):
            value = value.astimezone(_IST)
        return f"{value:%d/%m/%Y}"
    dates = [("Created on", row.get("created_at"))]
    if row.get("status") == "RELEASED":
        dates.append(("Released on", row.get("release_date")))
    else:
        dates.append(("Updated on", row.get("updated_at")))
    lines = "".join(
        f'<div>{label} <span>{day(value) if value else "not set"}</span></div>'
        for label, value in dates
    )
    return (f'<div class="ssmw-head"><div class="ssmw-head-main">{body}</div>'
            f'<div class="ssmw-dates">{lines}</div></div>')


_CREDITS = (("Composer", "composer"), ("Lyricist", "lyricist"),
            ("Singer", "singers"), ("Music Producer", "music_producer"))


def credits(row: Row, *extra: str | None) -> str:
    """The credits line on a song card, always in the same order. Blank ones are left out."""
    parts = [f'{label}: <span style="color:#D4D4D4">{escape(row[field])}</span>'
             for label, field in _CREDITS if row.get(field)]
    line = ' <span style="color:#555555">&nbsp;|&nbsp;</span> '.join(parts)
    line = " · ".join(x for x in (line, *(escape(e) for e in extra if e)) if x)
    if not line:
        return ""
    return ('<div style="font-size:12px;line-height:1.7;color:#8F8F8F;margin-top:4px;'
            f'overflow-wrap:anywhere">{line}</div>')


def chips(items: Sequence[Any]) -> str:
    return "".join(
        '<span style="display:inline-block;background:#1F1C08;color:#FFFFFF;border-radius:999px;'
        f'padding:2px 10px;margin:4px 4px 0 0;font-size:12px">{escape(str(x))}</span>'
        for x in items
        if x
    )


def duration(seconds: float | None) -> str:
    if not seconds:
        return ""
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


# One worker, so quick like/unlike taps are saved in the order they were made.
_reaction_writes = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reaction")


def _react(key: tuple, value: int, write: Callable[[int], Any]) -> None:
    st.session_state._reactions[key] = (value, _reaction_writes.submit(write, value))


@st.fragment
def reaction_buttons(prefix: str, scope: str, song_id: int, saved: int,
                     write: Callable[[int], Any]) -> None:
    """Like and dislike. They change on screen at once and save in the background,
    and a tap only reruns these two buttons, not the page."""
    pending = st.session_state.setdefault("_reactions", {})
    key = (scope, song_id)
    value, job = pending.get(key, (saved, None))
    if job is not None and job.done():
        if job.exception() is not None:
            pending.pop(key)
            value = saved
            st.toast("Couldn't save that. Check your internet and try again.")
        elif value == saved:
            pending.pop(key)
    with st.container(horizontal=True, width="content"):
        for name, icon, mine in (("like", "thumb_up", 1), ("dislike", "thumb_down", -1)):
            st.button("", icon=f":material/{icon}:", key=f"{prefix}{name}_{song_id}",
                      help=name.capitalize(), type="primary" if value == mine else "secondary",
                      on_click=_react, args=(key, 0 if value == mine else mine, write))


PER_PAGE = 15


def _turn_page(state_key: str, to: int) -> None:
    st.session_state[state_key] = to
    st.session_state._scroll_up = st.session_state.get("_scroll_up", 0) + 1


def paginate(rows: Sequence[Any], key: str, reset_on: Any = None) -> tuple[Sequence[Any], int]:
    """The rows for the current page and the index of the first one.
    Goes back to page 1 whenever reset_on changes (a new search, say).
    Call pager() with the same key underneath the list."""
    state_key = f"page_of_{key}"
    if st.session_state.get(f"{state_key}_for") != reset_on:
        st.session_state[f"{state_key}_for"] = reset_on
        st.session_state[state_key] = 0
    last = max(0, (len(rows) - 1) // PER_PAGE)
    page = min(st.session_state.get(state_key, 0), last)
    st.session_state[state_key] = page
    start = page * PER_PAGE
    return rows[start:start + PER_PAGE], start


_PAGER_CSS = """<style>
[class*="st-key-pager_"] {
  width: fit-content !important; max-width: 100%; margin: 10px auto 4px;
  flex-direction: row !important; flex-wrap: nowrap !important; gap: 4px !important;
  padding: 6px; border-radius: 999px; background: #0E0E0E; border: 1px solid #262626;
}
[class*="st-key-pager_"] > div { width: auto !important; min-width: 0 !important; flex: 0 0 auto !important; }
[class*="st-key-pager_"] button {
  min-width: 38px !important; width: auto !important; height: 38px !important; min-height: 38px !important;
  padding: 0 8px !important; border-radius: 999px !important; border: none !important;
  box-shadow: none !important; transition: background .15s, color .15s;
}
[class*="st-key-pager_"] button[kind="secondary"] { background: transparent !important; color: #D4D4D4 !important; }
[class*="st-key-pager_"] button[kind="secondary"]:hover:not(:disabled) { background: #2A2710 !important; color: #F5D84A !important; }
[class*="st-key-pager_"] button[kind="primary"] { background: #F5D84A !important; color: #000 !important; }
[class*="st-key-pager_"] button[kind="primary"] p { color: #000 !important; font-weight: 600; }
[class*="st-key-pager_"] button:disabled { opacity: .3; }
@media (max-width: 640px) {
  [class*="st-key-pager_"] { gap: 1px !important; padding: 4px; }
  [class*="st-key-pager_"] button { min-width: 34px !important; padding: 0 4px !important; }
  [class*="st-key-pager_"] [class*="_prev"] button p, [class*="st-key-pager_"] [class*="_next"] button p { display: none; }
}
</style>"""


def _page_slots(page: int, pages: int) -> list[int | None]:
    """Page indexes to show, with None for a gap. Never more than 7 slots."""
    if pages <= 7:
        return list(range(pages))
    if page <= 3:
        return [0, 1, 2, 3, 4, None, pages - 1]
    if page >= pages - 4:
        return [0, None, *range(pages - 5, pages)]
    return [0, None, page - 1, page, page + 1, None, pages - 1]


def pager(total: int, key: str) -> None:
    if nonce := st.session_state.pop("_scroll_up", None):
        st.html(f"""<script>/* {nonce} */
            document.querySelectorAll('[data-testid="stMain"], [data-testid="stAppViewContainer"]')
              .forEach(e => e.scrollTo(0, 0));
            window.scrollTo(0, 0);</script>""", unsafe_allow_javascript=True)
    pages = -(-total // PER_PAGE)
    if pages < 2:
        return
    state_key = f"page_of_{key}"
    page = st.session_state.get(state_key, 0)
    st.html(_PAGER_CSS)
    with st.container(horizontal=True, horizontal_alignment="center", vertical_alignment="center",
                      key=f"pager_{key}"):
        st.button("Prev", icon=":material/chevron_left:", key=f"{key}_prev",
                  disabled=page == 0, on_click=_turn_page, args=(state_key, page - 1))
        for i, slot in enumerate(_page_slots(page, pages)):
            if slot is None:
                st.button("…", key=f"{key}_gap_{i}", disabled=True)
            else:
                st.button(str(slot + 1), key=f"{key}_num_{slot}",
                          type="primary" if slot == page else "secondary",
                          on_click=_turn_page, args=(state_key, slot))
        st.button("Next", icon=":material/chevron_right:", icon_position="right", key=f"{key}_next",
                  disabled=page >= pages - 1, on_click=_turn_page, args=(state_key, page + 1))


def play_rows(rows: Sequence[Row], song_id: int | None = None, shuffle: bool = False) -> None:
    """Queue every row that has an MP3, starting at song_id if given."""
    playable = [r for r in rows if r["has_audio"]]
    start = next((i for i, r in enumerate(playable) if r["id"] == song_id), 0)
    player.play([player.track(r) for r in playable], start=start, shuffle=shuffle)


def _by_title(r: Row) -> tuple:
    return (r["title"].casefold(), r["id"])


def _by_date(r: Row) -> tuple:
    return (r["created_at"], r["id"])


# label -> (sort key, descending)
SORTS: dict[str, tuple[Callable[[Row], Any], bool]] = {
    "Newest first": (_by_date, True),
    "Oldest first": (_by_date, False),
    "A to Z": (_by_title, False),
    "Z to A": (_by_title, True),
    "Tempo: slow to fast": (lambda r: r["tempo"], False),
    "Tempo: fast to slow": (lambda r: r["tempo"], True),
}


# Turns off type-to-search in the sort box. Older Streamlit versions don't have the option.
NO_TYPING: dict[str, Any] = (
    {"filter_mode": None} if "filter_mode" in signature(st.selectbox).parameters else {}
)


def sort_rows(rows: Sequence[Row], choice: str) -> list[Row]:
    if choice not in SORTS:
        return list(rows)
    key, descending = SORTS[choice]
    if choice.startswith("Tempo"):  # songs with no tempo go last, in both directions
        filled = sorted((r for r in rows if r["tempo"]), key=key, reverse=descending)
        return filled + [r for r in rows if not r["tempo"]]
    return sorted(rows, key=key, reverse=descending)


def list_toolbar(rows: Sequence[Row], key: str, default: str = "Newest first",
                 play: bool = True) -> tuple[list[Row], str]:
    """Play all and Shuffle on the left, sort on the right.
    Returns the rows in the chosen order, and the choice."""
    options = list(SORTS) if default in SORTS else [default, *SORTS]
    bar = st.container(horizontal=True, horizontal_alignment="distribute",
                       vertical_alignment="center")
    with bar:
        left = st.container(horizontal=True, width="content")
        choice = st.selectbox("Sort by", options, key=f"{key}_sort",
                              label_visibility="collapsed", width=230, **NO_TYPING)
    ordered = sort_rows(rows, choice)
    empty = not any(r["has_audio"] for r in ordered)
    with left:
        if play:
            if st.button("Play all", icon=":material/play_arrow:", type="primary",
                         disabled=empty, key=f"{key}_play_all"):
                play_rows(ordered)
            if st.button("Shuffle", icon=":material/shuffle:", disabled=empty,
                         key=f"{key}_shuffle"):
                play_rows(ordered, shuffle=True)
    return ordered, choice


_RELEASE_FIELDS = [
    ("Music arranger", "music_arranger"),
    ("Recording engineer", "recording_engineer"),
    ("Mix and master engineer", "mix_master_engineer"),
    ("Music label", "music_label"),
    ("Production house", "production_house"),
]


@st.dialog("Lyrics", width="large")
def lyrics_dialog(song_id: int) -> None:
    song = songs.get_song(song_id)
    if song is None:
        st.warning("That song no longer exists.")
        return
    st.markdown(f"### {song['title']}")
    text = (song["lyrics"] or "").strip()
    if not text:
        st.caption("No lyrics added yet. Add them from Edit song.")
        return
    st.html('<div style="white-space:pre-wrap;line-height:1.7;font-size:15px;'
            f'user-select:text">{escape(text)}</div>')


def lyrics_button(song_id: int, scope: str = "") -> None:
    """Opens the lyrics without having to play the song."""
    if st.button("", icon="📝", help="Lyrics", key=f"lyrics_{scope}_{song_id}"):
        lyrics_dialog(song_id)


@st.dialog("Release details")
def release_dialog(song_id: int) -> None:
    song = songs.get_song(song_id)
    if song is None:
        st.warning("That song no longer exists.")
        return
    st.caption(song["title"])
    with st.form(f"release_{song_id}", border=False, enter_to_submit=False):
        urls = {
            field: st.text_input(f"{label} link (optional)", value=song[field] or "",
                                 placeholder=placeholder, key=f"rel_{song_id}_{field}")
            for field, (label, _, _, placeholder) in links.LINKS.items()
        }
        fields: dict[str, Any] = {
            field: st.text_input(label, value=song[field] or "", key=f"rel_{song_id}_{field}")
            for label, field in _RELEASE_FIELDS
        }
        fields["release_date"] = st.date_input(
            "Release date", value=song["release_date"], min_value=date(1950, 1, 1),
            max_value=date(2100, 12, 31), format="DD/MM/YYYY", key=f"rel_{song_id}_date")
        fields["release_note"] = st.text_area(
            "Release note", value=song["release_note"] or "", key=f"rel_{song_id}_note")
        if st.form_submit_button("Save release details", type="primary"):
            try:
                fields.update({f: links.clean(f, v) for f, v in urls.items()})
            except ValueError as exc:
                st.error(str(exc))
            else:
                songs.update_song(song_id, fields)
                flash("Release details saved")
                st.rerun()


@st.dialog("Enter passcode")
def exit_pitch_dialog() -> None:
    with st.form("exit_pitch", border=False):
        entered = st.text_input("Passcode", type="password")
        if st.form_submit_button("Unlock", type="primary"):
            if auth.check_passcode(entered):
                st.session_state.pitch_mode = False
                st.rerun()
            st.error("Wrong passcode.")


@st.dialog("Add to setlist")
def add_to_setlist_dialog(song_id: int) -> None:
    existing = setlists_db.list_setlists()
    names = {s["id"]: s["name"] for s in existing}
    chosen = st.selectbox("Setlist", list(names), format_func=names.get,
                          index=None, placeholder="Pick a setlist")
    new_name = st.text_input("Or create a new one", placeholder="Client name")
    if st.button("Add", type="primary"):
        if new_name.strip():
            chosen = setlists_db.create_setlist(new_name)
        if chosen is None:
            st.error("Pick a setlist or type a new name.")
            return
        setlists_db.add_songs(chosen, [song_id])
        flash("Added to setlist")
        st.rerun()


def links_and_feedback(*, setlist_id: int | None = None, song_id: int | None = None) -> None:
    target = {"setlist_id": setlist_id} if setlist_id is not None else {"song_id": song_id}
    links = shares.list_links(**target)
    st.markdown("**Links you've sent**")
    if not links:
        st.caption("No links yet.")
    for link in links:
        with st.container(border=True):
            state = "Live" if link["is_live"] else ("Turned off" if link["revoked_at"] else "Expired")
            expiry = f", expires {link['expires_at']:%d %b %Y}" if link["expires_at"] else ""
            st.text(f"{link['client_name']}  ({state}{expiry})")
            if link["is_live"]:
                url = shares.link_url(link["token"])
                st.code(url, language=None, wrap_lines=True)
                with st.container(horizontal=True):
                    st.link_button("WhatsApp", "https://wa.me/?text=" + quote(url, safe=""))
                    st.button("Turn off", key=f"revoke_{link['id']}",
                              on_click=shares.revoke_link, args=(link["id"],))
            elif link["revoked_at"]:
                st.button("Turn back on", key=f"restore_{link['id']}",
                          on_click=shares.restore_link, args=(link["id"],))

    st.markdown("**Client feedback**")
    items = shares.feedback(**target)
    if not items:
        st.caption("No likes, dislikes or comments yet.")
    for f in items:
        with st.container(border=True):
            if f["reaction"] == 1:
                what = "Liked"
            elif f["reaction"] == -1:
                what = "Disliked"
            else:
                what = "Commented"
            st.text(f"{f['client_name']}  |  {f['title']}  |  {what}")
            if f["body"]:
                st.text(f["body"])
            st.caption(f"{f['at'].astimezone(timezone(timedelta(hours=5, minutes=30))):%d %b, %I:%M %p}")


@st.dialog("Share with a client")
def share_dialog(*, setlist_id: int | None = None, song_id: int | None = None) -> None:
    client = st.text_input("Client name", placeholder="T-Series")
    show_lyrics = st.toggle("Let them see lyrics")
    days = st.selectbox("Link expires", [None, 7, 30, 90],
                        format_func=lambda d: "Never" if d is None else f"In {d} days")
    if st.button("Create link", type="primary"):
        try:
            expires = datetime.now(timezone.utc) + timedelta(days=days) if days else None
            shares.create_link(client, setlist_id=setlist_id, song_id=song_id,
                               show_lyrics=show_lyrics, expires_at=expires)
        except ValueError as exc:
            st.error(str(exc))
    if song_id is not None:
        st.divider()
        links_and_feedback(song_id=song_id)