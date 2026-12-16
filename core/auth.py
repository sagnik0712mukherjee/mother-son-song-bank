"""Passcode lock for the owner side. Client share links never go through this.

After a correct passcode, a signed token is kept in the browser's localStorage,
so that phone or laptop stays unlocked for 90 days. Changing the passcode or
cookie_secret in secrets signs every device out.
"""

import hashlib
import hmac
import time
from pathlib import Path

import streamlit as st

_LOGO = Path(__file__).resolve().parents[1] / "assets" / "logo.png"

_REMEMBER_DAYS = 90
_STORAGE_KEY = "ssmw_owner_token"

_JS = """
export default function(component) {
    const { data, setStateValue } = component;
    let stored = "";
    try {
        if (data.action === "write") localStorage.setItem(data.key, data.token);
        if (data.action === "clear") localStorage.removeItem(data.key);
        stored = localStorage.getItem(data.key) || "";
    } catch (e) {}
    if (data.action === "read") setStateValue("stored", stored);
}
"""

_storage = st.components.v2.component("owner_token_storage", js=_JS)


def share_token() -> str | None:
    """The token if this visit is a client link, otherwise None."""
    return st.query_params.get("share") or None


def _secrets() -> tuple[str, str]:
    cfg = st.secrets["auth"]
    passcode, secret = str(cfg["passcode"]), str(cfg["cookie_secret"])
    if passcode in ("", "choose-your-passcode") or secret in ("", "paste-generated-value"):
        st.error("Set your own passcode and cookie_secret in .streamlit/secrets.toml first.")
        st.stop()
    return passcode, secret


def _sign(expiry: int) -> str:
    passcode, secret = _secrets()
    message = f"{expiry}:{passcode}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def _new_token() -> str:
    expiry = int(time.time()) + _REMEMBER_DAYS * 86400
    return f"{expiry}.{_sign(expiry)}"


def _is_valid(token: str) -> bool:
    expiry, _, signature = token.partition(".")
    if not (expiry.isascii() and expiry.isdigit() and signature.isascii()):
        return False
    if int(expiry) < time.time():
        return False
    return hmac.compare_digest(signature, _sign(int(expiry)))


def _sync(action: str, token: str = "") -> str | None:
    result = _storage(
        key=f"owner_token_{action}",
        data={"action": action, "key": _STORAGE_KEY, "token": token},
        default={"stored": None},
        on_stored_change=lambda: None,
        height=1,
    )
    return result.stored


def require_owner() -> None:
    """Call at the top of the owner app. Returns if unlocked, otherwise stops the script."""
    state = st.session_state
    passcode, _ = _secrets()

    if state.get("owner_token"):
        # In Pitch mode nothing is remembered, so a refresh asks for the passcode.
        if state.get("pitch_mode"):
            _sync("clear")
        else:
            _sync("write", state.owner_token)
        return

    if state.get("owner_locked"):
        _sync("clear")
    else:
        stored = _sync("read")
        if stored is None:  # the browser hasn't answered yet; it triggers a rerun
            st.caption("Opening your music world...")
            st.stop()
        if stored and _is_valid(stored):
            state.owner_token = stored
            st.rerun()

    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        st.image(str(_LOGO), width="stretch")
        with st.form("unlock"):
            entered = st.text_input("Passcode", type="password")
            submitted = st.form_submit_button("Unlock", type="primary", width="stretch")
        if submitted:
            if hmac.compare_digest(entered.encode(), passcode.encode()):
                state.owner_locked = False
                state.owner_token = _new_token()
                st.rerun()
            time.sleep(1.5)  # slows down guessing
            st.error("Wrong passcode.")
    st.stop()


def check_passcode(entered: str) -> bool:
    passcode, _ = _secrets()
    ok = hmac.compare_digest(entered.encode(), passcode.encode())
    if not ok:
        time.sleep(1.5)
    return ok


def lock() -> None:
    """Sign this device out. Use as a button's on_click."""
    st.session_state.pop("owner_token", None)
    st.session_state.owner_locked = True
