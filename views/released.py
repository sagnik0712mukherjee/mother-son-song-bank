"""Released songs, with their full credits."""

import streamlit as st

from core import links
from db import songs
from views import common as ui

_GROUPS = {
    "Creative": [("Composer", "composer"), ("Singer(s)", "singers"), ("Lyricist", "lyricist"),
                 ("Music arranger", "music_arranger"), ("Music producer", "music_producer")],
    "Engineering": [("Recording engineer", "recording_engineer"),
                    ("Mix and master engineer", "mix_master_engineer")],
    "Release": [("Music label", "music_label"), ("Production house", "production_house"),
                ("Release date", "release_date"), ("Release note", "release_note")],
    "Musical": [("Key", "musical_key"), ("Tempo", "tempo"),
                ("Time signature", "time_signature"), ("Genre", "tags")],
}


def _value(row, field: str) -> str:
    v = row[field]
    if field == "tags":
        return ", ".join(v)
    if field == "release_date" and v:
        return f"{v:%d %b %Y}"
    return str(v) if v else ""


def _mark_released() -> None:
    others = {r["id"]: r["title"] for r in songs.list_songs() if r["status"] != "RELEASED"}
    if not others:
        return
    with st.expander("Mark a song as released", icon=":material/add:"):
        chosen = st.selectbox("Song", list(others), format_func=others.get, index=None,
                              placeholder="Pick a song from your library",
                              label_visibility="collapsed")
        if st.button("Mark as released and add details", type="primary",
                     disabled=chosen is None):
            songs.update_song(chosen, {"status": "RELEASED"})
            st.session_state.open_release = chosen
            st.rerun()


def render() -> None:
    st.header("Released")
    pitch = st.session_state.get("pitch_mode", False)
    rows = songs.list_songs(statuses=["RELEASED"], pitch_mode=pitch)
    if not pitch:
        _mark_released()
        if (song_id := st.session_state.pop("open_release", None)) is not None:
            ui.release_dialog(song_id)
    if not rows:
        st.caption("No released songs yet.")
        return

    rows, order = ui.list_toolbar(rows, "released", play=any(r["has_audio"] for r in rows))
    shown, _ = ui.paginate(rows, "released", reset_on=order)
    for row in shown:
        with st.container(border=True, key=f"songcard_{row['id']}_released"):
            summary = [row["singers"], row["musical_key"],
                       f"{row['tempo']} BPM" if row["tempo"] else None,
                       _value(row, "release_date"), *row["tags"]]
            st.html(links.with_thumbnail(row,
                    f'<span style="font-size:17px">{ui.escape(row["title"])}</span> &nbsp;'
                    f'{ui.badge("RELEASED")}<div>{ui.chips(summary)}</div>'))
            links.buttons(row)
            with st.container(horizontal=True):
                if row["has_audio"] and st.button(
                        "", icon=":material/play_arrow:", type="primary", help="Play",
                        key=f"rel_play_{row['id']}"):
                    ui.play_rows(rows, row["id"])
                if not pitch:
                    if st.button("Release details", icon=":material/album:",
                                 key=f"rel_info_{row['id']}"):
                        ui.release_dialog(row["id"])
                    st.button("Edit song", icon=":material/edit:", key=f"rel_edit_{row['id']}",
                              on_click=ui.edit_song, args=(row["id"],))
            with st.expander("All details"):
                for group, fields in _GROUPS.items():
                    lines = "".join(
                        '<div style="display:flex;justify-content:space-between;gap:16px;'
                        'padding:5px 0;font-size:13px">'
                        f'<span style="color:#A3A3A3">{label}</span>'
                        f'<span style="text-align:right">{ui.escape(_value(row, f)) or "—"}</span></div>'
                        for label, f in fields
                    )
                    st.html('<div style="color:#F5D84A;font-family:Georgia,serif;margin-top:8px">'
                            f"{group}</div>{lines}")
    ui.pager(len(rows), "released")