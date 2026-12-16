"""What a client sees when they open a share link. Nothing but the shared songs.

Only talks to the database through db/shares.py, which re-checks the link every time.
"""

from functools import partial

import streamlit as st

from components.player import player
from db import shares
from views import common as ui


def _track(row) -> player.Track:
    item = player.track(row)
    item["lyrics"] = item["lyrics"] or " "  # blank page when lyrics aren't shared
    return item


def render(token: str) -> None:
    link = shares.open_link(token)
    if link is None:
        st.header("This link is no longer active")
        st.caption("Ask Sagnik for a new one.")
        return

    st.image(str(ui.LOGO), width=150)
    st.header(link["setlist_name"] or "A song for you")
    rows = shares.shared_songs(token)
    order = None
    playable = [r for r in rows if r["has_audio"]]
    if not rows:
        st.caption("There are no songs here right now.")

    if len(rows) > 1:
        bar = st.container(horizontal=True, horizontal_alignment="distribute",
                           vertical_alignment="center")
        with bar:
            left = st.container(horizontal=True, width="content")
            order = st.selectbox("Sort by", ["Default order", *ui.SORTS], key="client_sort",
                                 label_visibility="collapsed", width=230, **ui.NO_TYPING)
        rows = ui.sort_rows(rows, order)
        playable = [r for r in rows if r["has_audio"]]
        if len(playable) > 1:
            with left:
                if st.button("Play all", icon=":material/play_arrow:", type="primary"):
                    player.play([_track(r) for r in playable])
                if st.button("Shuffle", icon=":material/shuffle:"):
                    player.play([_track(r) for r in playable], shuffle=True)

    shown, _ = ui.paginate(rows, "client", reset_on=order)
    for row in shown:
        sid, mine = row["id"], row["reaction"]
        with st.container(border=True, key=f"songcard_{sid}_client"):
            vocals = f"Vocals: {row['singers']}" if row["singers"] else None
            line = " · ".join(x for x in (vocals, ui.duration(row["duration_sec"])) if x)
            st.html(f'<span style="font-size:16px">{ui.escape(row["title"])}</span>'
                    f'<div style="font-size:12px;color:#A3A3A3;margin-top:4px">{ui.escape(line)}</div>')
            with st.container(horizontal=True):
                if st.button("", icon=":material/play_arrow:", type="primary", help="Play",
                             key=f"c_play_{sid}", disabled=not row["has_audio"]):
                    start = [r["id"] for r in playable].index(sid)
                    player.play([_track(r) for r in playable], start=start)
                ui.reaction_buttons("c_", token, sid, mine,
                                    partial(shares.set_client_reaction, token, sid))
            n = len(row["comments"])
            with st.expander(f"Comments ({n})" if n else "Add a comment",
                             icon=":material/chat_bubble:"):
                for body in row["comments"]:
                    st.text(body)
                with st.form(f"c_form_{sid}", clear_on_submit=True, border=False):
                    body = st.text_area("Comment", key=f"c_body_{sid}", max_chars=2000,
                                        label_visibility="collapsed",
                                        placeholder="What did you think?")
                    if st.form_submit_button("Send"):
                        try:
                            ok = shares.add_client_comment(token, sid, body)
                        except ValueError as exc:
                            st.error(str(exc))
                        else:
                            if ok:
                                st.rerun()
                            st.error("This link isn't accepting comments any more.")

    ui.pager(len(rows), "client")
    player.render(loader=partial(shares.shared_audio, token))