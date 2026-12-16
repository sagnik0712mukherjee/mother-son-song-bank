"""The home screen: search, filter and play the whole catalogue."""

from functools import partial

import streamlit as st

from components.player import player
from core import links
from db import songs, tags
from db.connection import Row
from views import common as ui


# Streamlit only sends a text box's value on Enter. Typing keeps waiting for that,
# but emptying a box sends it straight away, so the full list comes back.
_RESET_ON_CLEAR = """<script>
if (!window.__ssmwClear) {
  window.__ssmwClear = true;
  const boxes = 'input[placeholder="Title, lyrics, singer, tag"], input[placeholder="Any singer"]';
  document.addEventListener("input", e => {
    const el = e.target;
    if (!el.matches || !el.matches(boxes) || el.value) return;
    setTimeout(() => {
      if (el.value || !el.isConnected) return;
      el.dispatchEvent(new KeyboardEvent("keydown",
        { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
    }, 350);
  }, true);
}
</script>"""


def _filters(pitch: bool) -> tuple[list[Row], tuple]:
    query = st.text_input("Search", placeholder="Title, lyrics, singer, tag",
                          icon=":material/search:", label_visibility="collapsed")
    voice = st.pills("Voice", songs.VOICES)
    voices = [voice] if voice else []
    signatures = songs.used_time_signatures()
    signature = st.pills("Time signature", signatures) if signatures else None
    all_tags = [t for t in tags.list_tags() if t["song_count"]]
    names = {t["id"]: t["name"] for t in all_tags}
    selected = st.pills("Mood and style", list(names), format_func=names.get,
                        selection_mode="multi") if names else []
    match_all = False
    if len(selected) > 1:
        mode = st.segmented_control("Match", ["Any tag", "All tags"], default="Any tag",
                                    label_visibility="collapsed")
        match_all = mode == "All tags"

    with st.expander("More filters", icon=":material/tune:"):
        statuses = []
        if not pitch:
            statuses = st.multiselect("Status", list(songs.STATUSES),
                                      format_func=lambda s: songs.STATUSES[s].label)
        key = st.selectbox("Key", songs.used_keys(), index=None, placeholder="Any key")
        singer = st.text_input("Singer", placeholder="Any singer")
        left, right = st.columns(2)
        tempo_min = left.number_input("Tempo from (BPM)", min_value=20, max_value=400, step=1,
                                      value=None, placeholder="Any")
        tempo_max = right.number_input("Tempo to (BPM)", min_value=20, max_value=400, step=1,
                                       value=None, placeholder="Any")
        if tempo_min is not None and tempo_max is not None and tempo_min > tempo_max:
            tempo_min, tempo_max = tempo_max, tempo_min
        if tempo_min is not None or tempo_max is not None:
            st.caption("Songs with no tempo filled in are hidden while this is on.")

    rows = songs.list_songs(query=query, tag_ids=selected, match_all_tags=match_all,
                            statuses=statuses, musical_key=key,
                            singer=singer.strip() or None, pitch_mode=pitch,
                            tempo_min=tempo_min, tempo_max=tempo_max, voices=voices,
                            time_signature=signature)
    return rows, (query, tuple(voices), signature, tuple(selected), match_all, tuple(statuses), key, singer, tempo_min, tempo_max, pitch)


def _set_voice(song_id: int, key: str) -> None:
    songs.update_song(song_id, {"vocal_type": st.session_state[key]})


def _set_time_signature(song_id: int, key: str) -> None:
    songs.update_song(song_id, {"time_signature": st.session_state[key]})


def _song_card(row: Row, rows: list[Row], pitch: bool) -> None:
    sid = row["id"]
    with st.container(border=True, key=f"songcard_{sid}_library"):
        vocals = f"Vocals: {row['singers']}" if row["singers"] else None
        line = " · ".join(x for x in (vocals, ui.duration(row["duration_sec"])) if x)
        released = row["status"] == "RELEASED"
        if not row["has_audio"] and not released:
            line = " · ".join(x for x in (line, "No MP3 yet") if x)
        head = f'<span style="font-size:16px">{ui.escape(row["title"])}</span>'
        if not pitch:
            head += " &nbsp;" + ui.badge(row["status"])
        head += ui.song_info(row)
        body = (f'{head}<div style="font-size:12px;color:#A3A3A3;margin-top:4px">'
                f'{ui.escape(line)}</div>{ui.chips(row["tags"])}')
        st.html(ui.with_dates(row, links.with_thumbnail(row, body) if released else body))
        if released:
            links.buttons(row)

        with st.container(horizontal=True, vertical_alignment="center"):
            if row["has_audio"] or not released:
                if st.button("", icon=":material/play_arrow:", type="primary", key=f"play_{sid}",
                             disabled=not row["has_audio"],
                             help="Play" if row["has_audio"] else "No MP3 yet"):
                    ui.play_rows(rows, sid)
            if pitch:
                return
            ui.reaction_buttons("", "owner", sid, row["my_reaction"],
                                partial(songs.set_my_reaction, sid))
            with st.popover("", icon=":material/more_horiz:"):
                if row["has_audio"]:
                    if st.button("Play next", icon=":material/playlist_play:", key=f"next_{sid}"):
                        player.play_next(player.track(row))
                    if st.button("Add to queue", icon=":material/queue_music:", key=f"queue_{sid}"):
                        player.add_to_queue(player.track(row))
                if st.button("Add to setlist", icon=":material/playlist_add:", key=f"setlist_{sid}"):
                    ui.add_to_setlist_dialog(sid)
                if row["status"] != "DROPPED":
                    if st.button("Share and feedback", icon=":material/share:", key=f"share_{sid}"):
                        ui.share_dialog(song_id=sid)
                st.pills("Voice", songs.VOICES, default=row["vocal_type"], key=f"voice_{sid}",
                         on_change=_set_voice, args=(sid, f"voice_{sid}"))
                current = row["time_signature"]
                options = list(dict.fromkeys([*songs.TIME_SIGNATURES, *([current] if current else [])]))
                st.pills("Time signature", options, default=current, key=f"timesig_{sid}",
                         on_change=_set_time_signature, args=(sid, f"timesig_{sid}"))
                st.button("Edit song", icon=":material/edit:", key=f"edit_{sid}",
                          on_click=ui.edit_song, args=(sid,))
            if row["status"] != "DROPPED":
                if st.button("Release details", icon=":material/album:", key=f"release_{sid}"):
                    ui.release_dialog(sid)


def render() -> None:
    st.header("Library")
    st.html(_RESET_ON_CLEAR, unsafe_allow_javascript=True)
    pitch = st.session_state.get("pitch_mode", False)

    rows, filters = _filters(pitch)
    if not rows:
        st.caption("No songs match.")
        return
    st.caption(f"{len(rows)} song{'s' if len(rows) != 1 else ''}")
    rows, order = ui.list_toolbar(rows, "library")
    shown, _ = ui.paginate(rows, "library", reset_on=(filters, order))
    for row in shown:
        _song_card(row, rows, pitch)
    ui.pager(len(rows), "library")