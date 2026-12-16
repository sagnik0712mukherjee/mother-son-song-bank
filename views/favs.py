"""My Favs: every song the owner has liked, as a playlist."""

import streamlit as st

from db import songs
from views import common as ui
from views.library import _song_card


def render() -> None:
    st.header("My Favs")
    rows = [r for r in songs.list_songs() if r["my_reaction"] == 1]
    if not rows:
        st.caption("Nothing here yet. Like a song and it shows up here.")
        return
    st.caption(f"{len(rows)} song{'s' if len(rows) != 1 else ''}")
    rows, order = ui.list_toolbar(rows, "favs")
    shown, _ = ui.paginate(rows, "favs", reset_on=order)
    for row in shown:
        _song_card(row, rows, False)
    ui.pager(len(rows), "favs")
