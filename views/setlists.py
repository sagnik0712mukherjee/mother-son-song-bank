"""Client setlists: build them, order them, share them, read the feedback."""

import streamlit as st

from db import setlists as db
from db import shares, songs
from views import common as ui


@st.dialog("Delete setlist")
def _confirm_delete(setlist_id: int, name: str) -> None:
    st.write(f"This deletes {name}, every link you sent for it and all the client feedback.")
    st.caption("Your songs stay in the library.")
    if st.button("Delete for good", type="primary"):
        db.delete_setlist(setlist_id)
        ui.flash("Setlist deleted")
        st.session_state.setlist_id = None
        st.rerun()


def _index() -> None:
    st.header("Setlists")
    with st.form("new_setlist", clear_on_submit=True, border=False):
        name = st.text_input("New setlist", placeholder="Client name")
        if st.form_submit_button("Create", icon=":material/add:"):
            try:
                st.session_state.setlist_id = db.create_setlist(name)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.rerun()

    for sl in db.list_setlists():
        n = sl["song_count"]
        with st.container(horizontal=True, vertical_alignment="center"):
            st.button(f"{sl['name']}  ·  {n} song{'s' if n != 1 else ''}",
                      icon=":material/queue_music:", key=f"open_{sl['id']}", width="stretch",
                      on_click=ui.go, args=("setlists",), kwargs={"setlist_id": sl["id"]})
            if st.button("", icon=":material/delete:", key=f"delete_{sl['id']}",
                         help="Delete setlist"):
                _confirm_delete(sl["id"], sl["name"])


def _move(setlist_id: int, ids: list[int], i: int, step: int) -> None:
    ids = ids.copy()
    ids[i], ids[i + step] = ids[i + step], ids[i]
    db.reorder_songs(setlist_id, ids)
    songs.mark_setlist_reordered(setlist_id)


def _client_feedback(items: list) -> None:
    """Likes, dislikes and comments for one song, right on its card."""
    if not items:
        return
    lines = []
    for icon, value in (("👍", 1), ("👎", -1)):
        names = [x["client_name"] for x in items if x["reaction"] == value]
        if names:
            lines.append(f"{icon} {', '.join(names)}")
    lines += [f"💬 {x['client_name']}: {x['body']}" for x in reversed(items) if x["body"]]
    st.html("".join(
        '<div style="font-size:13px;color:#A3A3A3;padding:2px 0;overflow-wrap:anywhere">'
        f"{ui.escape(line)}</div>" for line in lines))


def _detail(setlist: dict) -> None:
    sid = setlist["id"]
    st.button("All setlists", icon=":material/arrow_back:",
              on_click=ui.go, args=("setlists",), kwargs={"setlist_id": None})
    st.header(setlist["name"])
    if setlist["notes"]:
        st.text(setlist["notes"])

    rows = db.setlist_songs(sid)
    if not setlist["custom_order"]:
        rows = sorted(rows, key=lambda r: (r["created_at"], r["id"]), reverse=True)
    default = "Setlist order" if setlist["custom_order"] else "Newest first"
    rows, order = ui.list_toolbar(rows, f"sl{sid}", default=default)
    if st.button("Share with client", icon=":material/share:", disabled=not rows):
        ui.share_dialog(setlist_id=sid)

    songs_tab, clients_tab, edit_tab = st.tabs(["Songs", "Links and feedback", "Edit"])
    with songs_tab:
        ids = [r["id"] for r in rows]
        feedback = shares.feedback(setlist_id=sid)
        can_move = order == default  # moving while sorted would save the sorted order
        if not can_move:
            st.caption(f"Switch the sort back to {default} to move songs up or down.")
        shown, first = ui.paginate(rows, f"setlist_{sid}", reset_on=order)
        for i, row in enumerate(shown, start=first):
            with st.container(border=True, key=f"songcard_{row['id']}_setlist"):
                st.html(ui.with_dates(row,
                        f'<span style="font-size:15px">{i + 1}. {ui.escape(row["title"])}</span>'
                        f' &nbsp;{ui.badge(row["status"])}{ui.song_info(row)}{ui.credits(row)}'))
                if row["status"] == "DROPPED":
                    st.caption("Dropped, so clients won't see it.")
                _client_feedback([x for x in feedback if x["song_id"] == row["id"]])
                key = f"{sid}_{row['id']}"
                with st.container(horizontal=True):
                    if st.button("", icon=":material/play_arrow:", type="primary", help="Play",
                                 key=f"slplay_{key}", disabled=not row["has_audio"]):
                        ui.play_rows(rows, row["id"])
                    ui.lyrics_button(row["id"], f"sl{sid}")
                    if can_move and i > 0:
                        st.button("", icon=":material/arrow_upward:", help="Move up",
                                  key=f"up_{key}", on_click=_move, args=(sid, ids, i, -1))
                    if can_move and i < len(rows) - 1:
                        st.button("", icon=":material/arrow_downward:", help="Move down",
                                  key=f"down_{key}", on_click=_move, args=(sid, ids, i, 1))
                    st.button("", icon=":material/close:", help="Remove from setlist",
                              key=f"remove_{key}", on_click=db.remove_song, args=(sid, row["id"]))

        ui.pager(len(rows), f"setlist_{sid}")

        rest = {r["id"]: r["title"] for r in songs.list_songs()
                if r["id"] not in ids and r["status"] != "DROPPED"}
        with st.form(f"add_to_{sid}", clear_on_submit=True, border=False):
            picked = st.multiselect("Add songs", list(rest), format_func=lambda x: rest.get(x, str(x)),
                                    placeholder="Search your library")
            if st.form_submit_button("Add to setlist", icon=":material/add:") and picked:
                db.add_songs(sid, picked)
                st.rerun()

    with clients_tab:
        ui.links_and_feedback(setlist_id=sid)

    with edit_tab:
        with st.form(f"edit_{sid}", border=False):
            name = st.text_input("Name", value=setlist["name"])
            notes = st.text_area("Notes (only you see these)", value=setlist["notes"] or "")
            if st.form_submit_button("Save changes"):
                try:
                    db.update_setlist(sid, name, notes)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    ui.flash("Saved")
                    st.rerun()
        if st.button("Delete setlist", icon=":material/delete:"):
            _confirm_delete(sid, setlist["name"])


def render() -> None:
    chosen = st.session_state.get("setlist_id")
    setlist = db.get_setlist(chosen) if chosen is not None else None
    if setlist:
        _detail(setlist)
    else:
        _index()