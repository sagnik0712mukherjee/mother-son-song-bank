"""Add a new song or edit every detail of an existing one."""

import logging
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from typing import Any

import streamlit as st

from core import links
from db import songs, tags
from views import common as ui

# Saves run off the script thread: the screen can show a spinner, and no tap can cut one short.
_saves = ThreadPoolExecutor(max_workers=2, thread_name_prefix="save")

_IST = timezone(timedelta(hours=5, minutes=30))
_DATE_FIELDS = (("created_at", "created"), ("updated_at", "updated"))

_TEXT_FIELDS = (
    "title", "musical_key", "time_signature", "composer", "singers",
    "lyricist", "music_producer", "lyrics", "comments",
)


def _write(song_id: int | None, fields: Mapping[str, Any], tag_names: Sequence[str],
           audio: songs.AudioFile | None, remove_audio: bool) -> None:
    tag_ids = [tags.get_or_create_tag(n) for n in tag_names]
    if song_id is None:
        songs.create_song(fields, tag_ids, audio)
    else:
        songs.update_song(song_id, fields, tag_ids, audio)
        if remove_audio and not audio:
            songs.delete_audio(song_id)


def _picked_dates(k: str) -> dict[str, datetime]:
    """Only dates the user actually typed or changed; blank or untouched ones stay automatic."""
    state = st.session_state
    original = state.get(f"{k}_orig", {})
    picked = {}
    for field, key in _DATE_FIELDS:
        day = state.get(f"{k}_{key}")
        if day is not None and day != original.get(field):
            picked[field] = datetime.combine(day, time(12, 0), tzinfo=_IST)
    created = state.get(f"{k}_created") or original.get("created_at")
    updated = state.get(f"{k}_updated") or original.get("updated_at")
    if created and updated and created > updated:
        raise ValueError("Created date can't be after the updated date.")
    return picked


def _save(song_id: int | None, k: str, back: str) -> None:
    state = st.session_state
    if state.get("saving"):
        return
    fields = {f: state[f"{k}_{f}"] for f in _TEXT_FIELDS}
    fields.update(status=state[f"{k}_status"], tempo=state[f"{k}_tempo"],
                  pitchable=state[f"{k}_pitchable"], vocal_type=state[f"{k}_voice"])
    upload = state.get(f"{k}_mp3")
    try:
        if not fields["title"].strip():
            raise ValueError("Song title can't be empty.")
        for field in links.LINKS:  # only on screen when the status is Released
            if f"{k}_{field}" in state:
                fields[field] = links.clean(field, state[f"{k}_{field}"])
        audio = songs.read_mp3(upload.name, upload.getvalue()) if upload else None
        fields.update(_picked_dates(k))
    except ValueError as exc:
        state.form_error = str(exc)
        return
    label = f"{'Adding' if song_id is None else 'Saving'} {fields['title'].strip()}"
    detail = f"Uploading {len(audio.data) / 1024 / 1024:.1f} MB of audio" if audio else ""
    job = _saves.submit(_write, song_id, fields, list(state[f"{k}_tags"]), audio,
                        bool(state.get(f"{k}_remove")))
    state.saving = {"job": job, "label": label, "detail": detail,
                    "next": back if song_id is not None else "library"}


@st.fragment(run_every=0.5)
def _progress() -> None:
    state = st.session_state
    saving = state.get("saving")
    if not saving:
        return
    job = saving["job"]
    if job.done():
        state.saving = None
        error = job.exception()
        if error is None:
            ui.flash("Saved")
            state.form_nonce = state.get("form_nonce", 0) + 1
            ui.go(saving["next"], editing=None)
        elif isinstance(error, ValueError):
            state.form_error = str(error)
        else:
            logging.getLogger(__name__).error("Saving a song failed", exc_info=error)
            state.form_error = "Couldn't save it. Check your internet and try again."
        st.rerun(scope="app")
    st.html(f'''
        <style>
          .ssmw-saving {{ position:fixed; inset:0; z-index:999985; background:rgba(0,0,0,.82);
            display:flex; flex-direction:column; align-items:center; justify-content:center;
            gap:14px; text-align:center; padding:24px; }}
          .ssmw-saving i {{ width:54px; height:54px; border-radius:50%; border:4px solid #2A2710;
            border-top-color:#F5D84A; animation:ssmw-spin .9s linear infinite; }}
          .ssmw-saving b {{ color:#FFFFFF; font:400 21px Georgia, serif; }}
          .ssmw-saving span {{ color:#A3A3A3; font-size:13px; }}
          @keyframes ssmw-spin {{ to {{ transform:rotate(360deg); }} }}
        </style>
        <div class="ssmw-saving" role="status"><i></i><b>{escape(saving["label"])}</b>
          <span>{escape(saving["detail"])}</span></div>''')


@st.dialog("Delete song")
def _confirm_delete(song_id: int, title: str) -> None:
    st.write(f"This permanently deletes {title}, its MP3 and all client feedback on it.")
    st.caption("If you only want it out of the way, set its status to Dropped instead.")
    if st.button("Delete for good", type="primary"):
        songs.delete_song(song_id)
        ui.flash("Song deleted")
        ui.go(st.session_state.get("return_to", "library"), editing=None)
        st.rerun()


def render() -> None:
    song_id = st.session_state.get("editing")
    song = songs.get_song(song_id) if song_id is not None else None
    if song_id is not None and song is None:
        st.warning("That song no longer exists.")
        st.session_state.editing = None
        return
    s = song or {}
    # A new prefix gives every field fresh state when a different song is opened.
    k = f"f{st.session_state.get('form_nonce', 0)}_{song_id}"

    st.header("Edit song" if song else "Add a song")
    back = st.session_state.get("return_to", "library")
    if song:
        st.button("Back", icon=":material/arrow_back:", on_click=ui.go, args=(back,),
                  kwargs={"editing": None})

    def text(label: str, field: str, default: str = "", **kw) -> str:
        return st.text_input(label, value=s.get(field) or default, key=f"{k}_{field}", **kw)

    known = [t["name"] for t in tags.list_tags()]
    statuses = list(songs.STATUSES)

    # Outside the form, so picking Released swaps the MP3 box for the link boxes at once.
    status = st.selectbox("Status", statuses, index=statuses.index(s.get("status", "WIP")),
                          format_func=lambda x: songs.STATUSES[x].label, key=f"{k}_status")

    with st.form(f"{k}_form", border=False, enter_to_submit=False):
        text("Song title", "title")

        if status == "RELEASED":
            st.subheader("Listen on")
            st.caption("All optional. Paste whichever links you have.")
            for field, (label, _, _, placeholder) in links.LINKS.items():
                text(label, field, placeholder=placeholder)
        else:
            st.subheader("Audio")
            if s.get("has_audio"):
                st.caption(f"Current MP3: {s['filename']} ({ui.duration(s['duration_sec'])}). "
                           "Upload another to replace it.")
            st.file_uploader("MP3", type="mp3", key=f"{k}_mp3", label_visibility="collapsed")
            if s.get("has_audio"):
                st.checkbox("Remove the current MP3", key=f"{k}_remove")

        st.subheader("Tags")
        st.multiselect("Tags", known, default=s.get("tags", []), accept_new_options=True,
                       key=f"{k}_tags", placeholder="Pick tags, or type a new one and press Enter",
                       label_visibility="collapsed")

        st.subheader("Voice")
        st.pills("Voice", songs.VOICES, default=s.get("vocal_type"), key=f"{k}_voice",
                 label_visibility="collapsed")

        st.subheader("Credits")
        text("Composer", "composer", default="" if song else "Swastika - Sagnik")
        text("Singer(s)", "singers", default="" if song else "AI")
        text("Lyricist", "lyricist", default="" if song else "Sagnik")
        text("Music producer", "music_producer", default="" if song else "Sagnik + AI")

        st.subheader("Musical")
        text("Key", "musical_key", placeholder="F#m")
        st.number_input("Tempo (BPM)", min_value=20, max_value=400, step=1,
                        value=s.get("tempo"), key=f"{k}_tempo")
        current = s.get("time_signature")
        st.pills("Time signature",
                 list(dict.fromkeys([*songs.TIME_SIGNATURES, *([current] if current else [])])),
                 default=current, key=f"{k}_time_signature")

        st.subheader("Lyrics")
        st.text_area("Lyrics", value=s.get("lyrics") or "", height=300,
                     key=f"{k}_lyrics", label_visibility="collapsed")

        st.subheader("Dates")
        st.caption("Optional. Leave blank to use today's date. Change them to back-date a song "
                   "or fix its history.")
        today = datetime.now(_IST).date()
        original = {f: s[f].astimezone(_IST).date() for f, _ in _DATE_FIELDS if s.get(f)}
        st.session_state[f"{k}_orig"] = original
        for field, key in _DATE_FIELDS:
            st.date_input("Created on" if key == "created" else "Updated on",
                          value=original.get(field), format="DD/MM/YYYY",
                          min_value=date(2000, 1, 1), max_value=today, key=f"{k}_{key}")

        st.subheader("Private")
        st.text_area("Comments (only you see these)", value=s.get("comments") or "",
                     key=f"{k}_comments")
        st.checkbox("Okay for pitching", value=s.get("pitchable", True), key=f"{k}_pitchable")

        st.form_submit_button("Save changes" if song else "Add song", type="primary",
                              icon=":material/check:", on_click=_save, args=(song_id, k, back))

    if st.session_state.get("saving"):
        _progress()
    if error := st.session_state.pop("form_error", None):
        st.error(error)

    if song:
        st.divider()
        if st.button("Delete song", icon=":material/delete:"):
            _confirm_delete(song_id, song["title"])