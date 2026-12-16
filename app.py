"""Swastika & Sagnik's Music World.  Run with:  streamlit run app.py"""

from pathlib import Path

import streamlit as st

st.set_page_config(
    page_title="Swastika & Sagnik's Music World",
    page_icon=str(Path(__file__).parent / "assets" / "logo.png"),
    initial_sidebar_state="expanded",
)

from components.player import player  # noqa: E402
from core import auth  # noqa: E402
from db import audio_cache  # noqa: E402
from db.songs import ensure_columns, get_audio  # noqa: E402
from db.tags import ensure_starter_tags  # noqa: E402
from views import (  # noqa: E402
    client,
    common,
    library,
    favs,
    released,
    setlists,
    settings,
    song_form,
)

# key: (label on laptop, label on phone, icon, view)
PAGES = {
    "library": ("Library", "Library", ":material/library_music:", library),
    "released": ("Released", "Released", ":material/album:", released),
    "song_form": ("Add song", "Add", ":material/add_circle:", song_form),
    "setlists": ("Setlists", "Setlists", ":material/queue_music:", setlists),
    "favs": ("My Favs", "Favs", ":material/favorite:", favs),
    "settings": ("Settings", "Settings", ":material/settings:", settings),
}
LOGO = common.LOGO
# Pitch mode hides adding, settings, and setlists (which hold other clients' feedback).
PITCH_PAGES = ("library", "released")


def open_page(key: str) -> None:
    if key == "song_form":
        common.edit_song(None)
    elif key == "setlists":
        common.go(key, setlist_id=None)
    else:
        common.go(key, editing=None)


def nav(where: str, current: str, visible: list[str]) -> None:
    phone = where == "phone"
    with st.container(key=f"nav_{where}"):
        for key in visible:
            desktop_label, phone_label, icon, _ = PAGES[key]
            st.button(
                phone_label if phone else desktop_label,
                icon=icon,
                key=f"nav_{where}_{key}",
                type="primary" if key == current else "secondary",
                width="stretch",
                on_click=open_page,
                args=(key,),
            )
        if st.session_state.get("pitch_mode"):
            if st.button("", icon=":material/lock:", key=f"nav_{where}_exit", width="stretch"):
                common.exit_pitch_dialog()


def main() -> None:
    st.html(Path(__file__).parent / "ui" / "theme.css")

    ensure_columns()
    token = auth.share_token()
    if token:  # a client link: no passcode, no navigation, only the shared songs
        client.render(token)
        return

    auth.require_owner()
    ensure_starter_tags()
    audio_cache.warm()

    state = st.session_state
    pitch = state.get("pitch_mode", False)
    visible = [k for k in PAGES if not pitch or k in PITCH_PAGES]
    page = state.get("page", "library")
    if page not in visible:
        page = state.page = "library"

    with st.sidebar:
        st.image(str(LOGO), width="stretch")
        nav("desktop", page, visible)
    nav("phone", page, visible)

    common.show_flash()
    PAGES[page][3].render()
    player.render(loader=get_audio)


main()