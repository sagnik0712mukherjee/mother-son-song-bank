"""Tags, storage, backup and locking the app."""

import json
import zipfile
from io import BytesIO

import streamlit as st

from core import auth
from db import songs, tags
from views import common as ui

_FREE_STORAGE_BYTES = 1024**3


def _backup() -> bytes:
    out = BytesIO()
    rows = songs.list_songs()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.writestr("songs.json", json.dumps(rows, indent=2, ensure_ascii=False, default=str))
        for row in rows:
            if row["has_audio"] and (data := songs.get_audio(row["id"])):
                safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in row["title"])
                z.writestr(f"mp3/{row['id']} - {safe}.mp3", data)
    return out.getvalue()


def _tags() -> None:
    st.subheader("Tags")
    all_tags = tags.list_tags()
    if not all_tags:
        st.caption("Tags appear here once you add them to songs.")
        return
    labels = {t["id"]: f"{t['name']}  ({t['song_count']})" for t in all_tags}
    names = {t["id"]: t["name"] for t in all_tags}
    tag_id = st.selectbox("Tag", list(labels), format_func=labels.get)
    rename_tab, merge_tab, delete_tab = st.tabs(["Rename", "Merge", "Delete"])

    def run(action, *args, done: str) -> None:
        try:
            action(*args)
        except ValueError as exc:
            st.error(str(exc))
        else:
            ui.flash(done)
            st.rerun()

    with rename_tab:
        new = st.text_input("New name", value=names[tag_id], key=f"rename_{tag_id}")
        if st.button("Rename"):
            run(tags.rename_tag, tag_id, new, done="Tag renamed")
    with merge_tab:
        others = [i for i in labels if i != tag_id]
        target = st.selectbox(f"Move every {names[tag_id]} song into", others,
                              format_func=labels.get, index=None, placeholder="Pick a tag")
        if st.button("Merge"):
            if target is None:
                st.error("Pick a tag to merge into.")
            else:
                run(tags.merge_tags, tag_id, target, done="Tags merged")
    with delete_tab:
        st.caption("Removes the tag from all songs. The songs stay.")
        sure = st.checkbox(f"Yes, delete {names[tag_id]}", key=f"sure_{tag_id}")
        if st.button("Delete tag"):
            if not sure:
                st.error("Tick the box first.")
            else:
                run(tags.delete_tag, tag_id, done="Tag deleted")


def _start_pitch() -> None:
    ui.go("library", pitch_mode=True, editing=None, setlist_id=None)


def render() -> None:
    st.header("Settings")
    st.subheader("Pitch mode")
    st.caption("For handing your phone or laptop to someone. They only see songs that are okay "
               "to pitch, with no editing, setlists or settings. You need your passcode to get out.")
    st.button("Start Pitch mode", icon=":material/present_to_all:", type="primary",
              on_click=_start_pitch)

    st.divider()
    _tags()

    st.divider()
    st.subheader("Storage")
    used = songs.storage_used_bytes()
    st.progress(min(used / _FREE_STORAGE_BYTES, 1.0),
                text=f"{used / 1024**2:,.0f} MB of 1 GB used on Neon")

    st.divider()
    st.subheader("Backup")
    st.caption("A zip with all your song details, lyrics and MP3s. "
               "It downloads every MP3, so it counts towards Neon's 5 GB monthly transfer.")
    st.download_button("Download backup", data=_backup, file_name="music-world-backup.zip",
                       mime="application/zip", icon=":material/download:", on_click="ignore")

    st.divider()
    st.button("Lock this device", icon=":material/lock:", on_click=auth.lock)
