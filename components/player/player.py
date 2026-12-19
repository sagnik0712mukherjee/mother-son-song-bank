"""The music player: one bar fixed to the bottom of the page, on every screen.

Playback, queue, shuffle and the autoplay modes all run in the browser, so
Streamlit reruns don't interrupt the song. Python is asked for one track at a time
(the current one, then the next one in advance) and answers with a URL on
Streamlit's media server, which the browser streams: playback starts after the
first few seconds of audio arrive, not after the whole file has.

Usage, from any view:
    player.play([player.track(row) for row in rows], start=2)
    player.play_next(player.track(row))
    player.add_to_queue(player.track(row))
And once, at the END of app.py (after the views have run):
    player.render(loader=get_audio)

Try it on its own:  streamlit run components/player/player.py
"""

import logging
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as StillLoading
from typing import Any

import streamlit as st
from streamlit import runtime

Track = dict[str, Any]
Loader = Callable[[int], bytes | None]

_COMMANDS = "_player_commands"
_WANTED = "_player_wanted"
_KEY = "music_player"
_JOBS = "_player_jobs"
_SENT = "_player_sent"
_SERVED = "_player_served"
_KEEP = 3  # MP3s kept available for streaming: previous, current, next
_RESEND_AFTER = 2  # seconds before the same URL may be sent to the browser again

# MP3s are fetched here, off the script thread, so a rerun can't cancel a download.
_downloads = ThreadPoolExecutor(max_workers=4, thread_name_prefix="mp3")


def track(row: Mapping[str, Any]) -> Track:
    """Build a player track from a song row (songs, setlist or client query)."""
    return {
        "id": int(row["id"]),
        "title": row["title"],
        "singers": row.get("singers") or "",
        "composer": row.get("composer") or "",
        "lyricist": row.get("lyricist") or "",
        "lyrics": row.get("lyrics") or "",
    }


def _send(action: str, **payload: Any) -> None:
    commands = st.session_state.setdefault(_COMMANDS, [])
    commands.append({"uid": uuid.uuid4().hex, "action": action, **payload})
    del commands[:-10]


def play(tracks: Sequence[Track], start: int = 0, shuffle: bool = False) -> None:
    if tracks:
        _send("play", tracks=list(tracks), start=start, shuffle=shuffle)


def play_next(item: Track) -> None:
    _send("next", tracks=[item])


def add_to_queue(item: Track) -> None:
    _send("queue", tracks=[item])


_CSS = """
.bar, .full { --gold:#F5D84A; --ink:#FFFFFF; --dim:#A3A3A3; --panel:#0B0B0B; --line:#262626;
  font-family: system-ui, -apple-system, sans-serif; color: var(--ink); box-sizing: border-box; }
.bar *, .full * { box-sizing: border-box; }
[hidden] { display: none !important; }
button { background: none; border: 0; color: inherit; cursor: pointer; padding: 8px;
  border-radius: 999px; display: inline-flex; align-items: center; justify-content: center;
  -webkit-tap-highlight-color: transparent; }
button svg { width: 22px; height: 22px; fill: none; stroke: currentColor; stroke-width: 1.8;
  stroke-linecap: round; stroke-linejoin: round; }
button.on { color: var(--gold); }
button.main { background: var(--gold); color: #000000; }
.bar { position: fixed; left: 0; right: 0; bottom: 0; z-index: 999990; background: var(--panel);
  border-top: 1px solid var(--line); display: grid; grid-template-columns: 1fr 1.4fr 1fr;
  gap: 12px; align-items: center; padding: 10px 16px calc(10px + env(safe-area-inset-bottom)); }
.meta { min-width: 0; cursor: pointer; }
.meta div { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.title { font-size: 14px; }
.meta .sub { font-size: 12px; line-height: 1.35; color: var(--dim); margin-top: 2px; white-space: pre; }
.controls { display: flex; align-items: center; justify-content: center; gap: 6px; }
.seekrow { display: flex; align-items: center; gap: 8px; font-size: 11px; color: var(--dim);
  font-variant-numeric: tabular-nums; }
input[type=range] { flex: 1; min-width: 0; accent-color: var(--gold); height: 18px; }
.right { display: flex; justify-content: flex-end; align-items: center; gap: 4px; }
.right input { flex: 0 0 90px; }
.full { position: fixed; inset: 0; z-index: 999995; background: #000000; display: flex;
  flex-direction: column; padding: calc(12px + env(safe-area-inset-top)) 20px
  calc(16px + env(safe-area-inset-bottom));
  opacity: 0; visibility: hidden; transform: translateY(48px); pointer-events: none;
  transition: opacity .42s ease, transform .5s cubic-bezier(.22,.8,.24,1), visibility 0s linear .5s; }
.full.open { opacity: 1; visibility: visible; transform: none; pointer-events: auto;
  transition: opacity .42s ease, transform .5s cubic-bezier(.22,.8,.24,1), visibility 0s; }
@media (prefers-reduced-motion: reduce) { .full, .full.open { transition: none; transform: none; } }
.top { display: flex; justify-content: space-between; align-items: center; }
.tabs button { font-size: 13px; padding: 8px 14px; color: var(--dim); }
.tabs button.on { color: var(--gold); background: #1F1C08; }
.head { text-align: center; margin: 12px 0 4px; }
.head .t { font-family: Georgia, serif; font-size: 24px; }
.head .s { font-size: 13px; color: var(--dim); margin-top: 4px; }
.body { flex: 1; min-height: 0; overflow-y: auto; width: 100%; max-width: 560px; margin: 0 auto; }
.lyrics { white-space: pre-wrap; text-align: center; font-family: Georgia, 'Times New Roman', serif;
  font-size: 19px; line-height: 2; color: #FFFFFF; padding: 40px 4px 60px; }
.body.fade { -webkit-mask-image: linear-gradient(transparent, #000 40px, #000 calc(100% - 56px), transparent);
  mask-image: linear-gradient(transparent, #000 40px, #000 calc(100% - 56px), transparent); }
.q { display: flex; align-items: center; gap: 8px; padding: 4px 4px 4px 12px; border-radius: 10px; }
.q.now { background: #141414; color: var(--gold); }
.q .grip { width: 28px; align-self: stretch; display: flex; align-items: center; justify-content: center;
  color: #6B6B6B; cursor: grab; touch-action: none; user-select: none; -webkit-user-select: none; flex: none; }
.q .grip svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; }
.q.drag { background: #1F1F1F; box-shadow: 0 4px 14px rgba(0,0,0,.6); position: relative; z-index: 2; }
.q.drag .grip { cursor: grabbing; color: var(--gold); }
.q { user-select: none; -webkit-user-select: none; }
.q .name { flex: 1; min-width: 0; cursor: pointer; padding: 10px 0; font-size: 14px; }
.foot { width: 100%; max-width: 560px; margin: 8px auto 0; }
.foot .controls { margin-top: 6px; justify-content: space-between; }
.msg { color: var(--gold); font-size: 12px; text-align: center; min-height: 16px; }
@media (max-width: 700px) {
  .bar { grid-template-columns: minmax(0, 1fr) auto; gap: 6px; padding-left: 12px; padding-right: 8px; }
  .bar .wide, .bar .right { display: none; }
  /* Title and buttons on the first row, seek bar across the second */
  .bar > div:not(.meta):not(.right) { display: contents; }
  .bar .meta { grid-column: 1; grid-row: 1; }
  .bar .controls { grid-column: 2; grid-row: 1; }
  .bar .seekrow { grid-column: 1 / -1; grid-row: 2; padding-right: 4px; }
  .bar .seekrow input { height: 30px; }
  /* Streamlit Cloud draws "Manage app" (or its badge) over the bottom-right corner. */
  .ssmw.cloud .bar { padding-bottom: calc(58px + env(safe-area-inset-bottom)); }
  .ssmw.cloud .full { padding-bottom: calc(64px + env(safe-area-inset-bottom)); }
}
@media (min-width: 701px) {
  .ssmw.cloud .full { padding-bottom: calc(56px + env(safe-area-inset-bottom)); }
}
@media (min-width: 701px) and (max-width: 1100px) {
  .ssmw.cloud .bar { padding-bottom: calc(54px + env(safe-area-inset-bottom)); }
}
@media (min-width: 1101px) {
  .ssmw.cloud .bar .right { padding-right: 175px; }
}
"""

_JS = r"""
const I = {
  play: '<path d="M8 5v14l11-7z"/>',
  pause: '<path d="M8 5v14M16 5v14"/>',
  prev: '<path d="M6 5v14M19 5l-10 7 10 7z"/>',
  next: '<path d="M18 5v14M5 5l10 7-10 7z"/>',
  shuffle: '<path d="M16 4h4v4M4 20 20 4M16 20h4v-4M4 4l5 5M14 14l6 6"/>',
  repeat: '<path d="M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4"/>',
  one: '<path d="M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4M11 10l1.5-1v6"/>',
  up: '<path d="M6 15l6-6 6 6"/>',
  down: '<path d="M6 9l6 6 6-6"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  grip: '<path d="M5 8h14M5 12h14M5 16h14"/>',
};
const svg = n => `<svg viewBox="0 0 24 24" aria-hidden="true">${I[n]}</svg>`;

function engine() {
  if (window.__ssmw) return window.__ssmw;
  const P = window.__ssmw = {
    audio: new Audio(), queue: [], original: [], index: -1,
    shuffle: false, mode: "next",
    cache: new Map(), missing: new Set(), failed: new Set(), seen: new Set(),
    retried: new Set(), resumeAt: 0,
    asking: null, askedAt: 0, loaded: null, wantPlay: false,
    tab: "lyrics", open: false, msg: "", send: null, ui: null, unlocked: false,
  };
  const a = P.audio;
  a.setAttribute("playsinline", "");

  // iOS only lets audio start after a tap, so bless the element on the first one.
  const unlock = () => {
    if (P.unlocked || a.src) return;
    P.unlocked = true;
    a.src = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQAAAAA=";
    a.play().catch(() => {});
  };
  document.addEventListener("pointerdown", unlock, true);
  document.addEventListener("touchend", unlock, true);

  P.current = () => P.queue[P.index] || null;

  P.nextIndex = () => (P.index + 1 < P.queue.length ? P.index + 1 : -1);

  P.pump = () => {
    const cur = P.current();
    if (cur && P.loaded !== cur.id && P.cache.has(cur.id)) {
      a.src = P.cache.get(cur.id);
      a.preload = "auto";
      P.loaded = cur.id;
      if (P.resumeAt) {
        const at = P.resumeAt; P.resumeAt = 0;
        a.addEventListener("loadedmetadata", () => { a.currentTime = at; }, { once: true });
      }
      if (P.wantPlay) P.start();
    }
    if (cur && P.missing.has(cur.id)) P.msg = "No MP3 available for this song.";
    if (cur && P.failed.has(cur.id)) P.msg = "Couldn't load it. Tap play to retry.";
    const ahead = P.nextIndex();
    for (const t of [cur, ahead >= 0 ? P.queue[ahead] : null]) {
      if (t && !P.cache.has(t.id) && !P.missing.has(t.id) && !P.failed.has(t.id)) {
        // The download runs on the server; check back about once a second until it lands.
        if (P.asking === t.id && Date.now() - P.askedAt < 700) return;
        P.asking = t.id; P.askedAt = Date.now();
        setTimeout(() => P.send && P.send("need", { id: t.id, at: Date.now() }), 0);
        return;
      }
    }
  };

  P.start = () => {
    a.play().then(() => { P.msg = ""; P.draw(); })
     .catch(e => { if (e.name === "NotAllowedError") { P.msg = "Tap play to start"; P.draw(); } });
  };

  P.go = (i, autoplay = true) => {
    if (i < 0 || i >= P.queue.length) return;
    a.pause();
    P.index = i; P.loaded = null; P.wantPlay = autoplay; P.msg = ""; P.resumeAt = 0;
    P.failed.clear(); P.retried.clear();
    P.pump(); P.media(); P.draw();
  };

  P.toggle = () => {
    if (!P.current()) return;
    if (P.loaded !== P.current().id) { P.wantPlay = true; P.failed.clear(); P.msg = ""; P.pump(); return; }
    if (a.paused) { P.wantPlay = true; P.start(); } else { P.wantPlay = false; a.pause(); }
  };

  P.next = () => P.go(P.index + 1);

  P.prev = () => {
    if (a.currentTime > 3 || P.index === 0) { a.currentTime = 0; return; }
    P.go(P.index - 1);
  };

  const mix = xs => {
    xs = xs.slice();
    for (let i = xs.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1)); [xs[i], xs[j]] = [xs[j], xs[i]];
    }
    return xs;
  };

  P.setShuffle = on => {
    P.shuffle = on;
    const cur = P.current();
    if (on) {
      const rest = P.queue.filter(t => t !== cur);
      P.queue = cur ? [cur, ...mix(rest)] : mix(rest);
      P.index = cur ? 0 : -1;
    } else {
      P.queue = P.original.slice();
      P.index = cur ? P.queue.indexOf(cur) : -1;
    }
    P.pump(); P.draw();
  };

  P.apply = c => {
    if (P.seen.has(c.uid)) return;
    P.seen.add(c.uid);
    const tracks = c.tracks.map(t => ({ ...t }));
    tracks.forEach(t => { P.missing.delete(t.id); P.failed.delete(t.id); });
    if (c.action === "play") {
      P.original = tracks; P.queue = tracks.slice(); P.index = -1; P.shuffle = false;
      let start = Math.min(Math.max(c.start, 0), tracks.length - 1);
      if (c.shuffle) {
        P.shuffle = true; P.queue = mix(tracks); start = 0;
      }
      P.go(start);
    } else {
      const t = tracks[0];
      if (!P.queue.length) { P.original = [t]; P.queue = [t]; P.go(0); return; }
      if (c.action === "next") {
        const cur = P.current();
        P.queue.splice(P.index + 1, 0, t);
        P.original.splice(P.original.indexOf(cur) + 1, 0, t);
      } else { P.queue.push(t); P.original.push(t); }
      P.pump(); P.draw();
    }
  };

  P.remove = i => {
    if (i === P.index) return;
    const [t] = P.queue.splice(i, 1);
    P.original.splice(P.original.indexOf(t), 1);
    if (i < P.index) P.index--;
    P.pump(); P.draw();
  };

  // Drag a song to a new place in the queue. The playing song stays the playing song.
  P.move = (from, to) => {
    if (from === to || from < 0 || to < 0 || from >= P.queue.length || to >= P.queue.length) return;
    const cur = P.current();
    const [t] = P.queue.splice(from, 1);
    P.queue.splice(to, 0, t);
    P.index = cur ? P.queue.indexOf(cur) : -1;
    // With shuffle off the queue is the playlist order; with it on, turning it off restores the old order.
    if (!P.shuffle) P.original = P.queue.slice();
    P.pump(); P.draw();
  };

  P.receive = f => {
    if (f.error) { P.failed.add(f.id); }
    else if (f.data === null) { P.missing.add(f.id); }
    else {
      // Relative to the page, because Streamlit Cloud serves the app from a sub-path.
      const dir = location.pathname.replace(/[^/]*$/, "");
      P.cache.set(f.id, location.origin + dir + f.data.replace(/^\/+/, ""));
    }
    if (P.asking === f.id) P.asking = null;
  };

  P.media = () => {
    if (!("mediaSession" in navigator)) return;
    const t = P.current();
    if (!t) return;
    navigator.mediaSession.metadata = new MediaMetadata({
      title: t.title, artist: t.singers, album: "Swastika & Sagnik's Music World" });
    const set = (k, fn) => { try { navigator.mediaSession.setActionHandler(k, fn); } catch (e) {} };
    set("play", P.toggle); set("pause", P.toggle);
    set("nexttrack", P.next); set("previoustrack", P.prev);
  };

  // A stream can drop (server restarted, link aged out): fetch it again once, same spot.
  a.addEventListener("error", () => {
    const id = P.loaded;
    if (id === null || id !== P.current()?.id) return;
    P.cache.delete(id); P.loaded = null;
    if (P.retried.has(id)) { P.failed.add(id); P.wantPlay = false; }
    else { P.retried.add(id); P.resumeAt = a.currentTime || 0; }
    P.pump(); P.draw();
  });
  a.addEventListener("ended", () => {
    if (P.loaded === null) return;
    if (P.mode === "one") { a.currentTime = 0; P.start(); }
    else if (P.mode === "next" && P.nextIndex() >= 0) { P.go(P.nextIndex()); }
    else { P.wantPlay = false; P.draw(); }
  });
  for (const e of ["play", "pause", "timeupdate", "loadedmetadata"])
    a.addEventListener(e, () => P.draw());
  setInterval(() => { if (P.current()) { P.pump(); P.draw(); } }, 500);
  setInterval(() => markCards(P), 250);
  for (const e of ["play", "pause"]) a.addEventListener(e, () => markCards(P));
  document.addEventListener("click", e => cardClick(P, e), true);

  P.draw = () => P.ui && P.ui();
  return P;
}

// Outlines the card of the song that's in the player. Views tag their cards
// with key="songcard_<song id>_<page>". Runs on a timer, so it follows
// next/autoplay and page changes without a Streamlit rerun.
const CARD_CSS = `
  [class*="st-key-songcard_"][data-ssmw] { position: relative;
    border-color: #F5D84A !important; background: rgba(245, 216, 74, .05);
    box-shadow: 0 0 0 2px #F5D84A, 0 0 22px rgba(245, 216, 74, .18); }
  [class*="st-key-songcard_"][data-ssmw]::after { position: absolute; top: -16px; right: 16px;
    font-size: 10px; font-weight: 600; letter-spacing: .14em; line-height: 1;
    padding: 6px 11px; border-radius: 999px; pointer-events: none; z-index: 2; }
  [class*="st-key-songcard_"][data-ssmw="playing"]::after { content: "NOW PLAYING";
    background: #F5D84A; color: #000000; }
  [class*="st-key-songcard_"][data-ssmw="paused"]::after { content: "PAUSED";
    background: #000000; color: #F5D84A; box-shadow: inset 0 0 0 1px #F5D84A; }
  [data-ssmw-btn="pause"] [data-testid="stIconMaterial"] { position: relative; color: transparent !important; }
  [data-ssmw-btn="pause"] [data-testid="stIconMaterial"]::after { content: "pause";
    position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
    color: #000000; }
  body:has([data-ssmw-btn="pause"]:hover) [data-testid="stTooltipContent"] { display: none !important; }
  @media (max-width: 700px) {
    [data-testid="stMainBlockContainer"] { padding-bottom: 13rem !important; }
    [class*="st-key-songcard_"][data-ssmw]::after { top: -11px; right: 18px; }
  }`;

function markCards(P) {
  if (!document.getElementById("ssmw-cards")) {
    const s = document.createElement("style");
    s.id = "ssmw-cards"; s.textContent = CARD_CSS;
    document.head.appendChild(s);
  }
  const t = P.current();
  const state = P.wantPlay || !P.audio.paused ? "playing" : "paused";
  document.querySelectorAll('[class*="st-key-songcard_"]').forEach(card => {
    const m = card.className.match(/st-key-songcard_(\d+)_/);
    if (t && m && +m[1] === t.id) {
      if (card.dataset.ssmw !== state) card.dataset.ssmw = state;
    } else if (card.dataset.ssmw) delete card.dataset.ssmw;
    // The card's own play button mirrors the one in the player bar.
    // All matches: Streamlit renders a second copy of the button for phones.
    const on = card.dataset.ssmw && P.loaded === t.id && !P.audio.paused;
    const want = on ? "pause" : "play";
    card.querySelectorAll('button [data-testid="stIconMaterial"]').forEach(icon => {
      if (icon.textContent.trim() !== "play_arrow") return;
      const btn = icon.closest("button");
      if (btn.dataset.ssmwBtn !== want) btn.dataset.ssmwBtn = want;
    });
  });
}

// On the current song's card, the button pauses and resumes instead of starting over.
function cardClick(P, e) {
  const btn = e.target.closest && e.target.closest("button[data-ssmw-btn]");
  if (!btn || btn.disabled || !btn.closest("[data-ssmw]") || !P.current()) return;
  e.preventDefault(); e.stopPropagation();
  P.toggle();
  markCards(P);
}

const fmt = s => isFinite(s) ? Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0") : "0:00";

function build(P, root) {
  const box = document.createElement("div");
  box.className = /\.streamlit\.app$/.test(location.hostname) ? "ssmw cloud" : "ssmw";
  const controls = full => `
    <div class="controls">
      <button data-a="shuffle" class="${full ? "" : "wide"}" aria-label="Shuffle">${svg("shuffle")}</button>
      <button data-a="prev" class="${full ? "" : "wide"}" aria-label="Previous">${svg("prev")}</button>
      <button data-a="toggle" class="main" aria-label="Play or pause"></button>
      <button data-a="next" aria-label="Next">${svg("next")}</button>
      <button data-a="mode" class="${full ? "" : "wide"}"></button>
    </div>
    <div class="seekrow"><span data-f="now"></span>
      <input type="range" data-a="seek" min="0" max="1000" value="0" aria-label="Seek">
      <span data-f="len"></span></div>`;
  box.innerHTML = `
    <div class="bar" hidden>
      <div class="meta" data-a="open"><div class="title" data-f="title"></div><div class="sub" data-f="sub"></div></div>
      <div>${controls(false)}</div>
      <div class="right">
        <input type="range" data-a="volume" min="0" max="100" value="100" aria-label="Volume">
        <button data-a="open" aria-label="Lyrics and queue">${svg("up")}</button>
      </div>
    </div>
    <div class="full">
      <div class="top">
        <button data-a="close" aria-label="Close">${svg("down")}</button>
        <div class="tabs"><button data-a="lyrics">Lyrics</button><button data-a="queue">Queue</button></div>
        <span style="width:38px"></span>
      </div>
      <div class="head"><div class="t" data-f="title"></div><div class="s" data-f="singers"></div></div>
      <div class="body"></div>
      <div class="foot"><div class="msg" data-f="msg"></div>${controls(true)}</div>
    </div>`;
  root.appendChild(box);

  box.addEventListener("click", e => {
    const b = e.target.closest("[data-a]");
    if (!b) return;
    const act = {
      toggle: P.toggle, next: P.next, prev: P.prev,
      shuffle: () => P.setShuffle(!P.shuffle),
      mode: () => { P.mode = { off: "next", next: "one", one: "off" }[P.mode]; },
      open: () => { P.open = true; }, close: () => { P.open = false; },
      lyrics: () => { P.tab = "lyrics"; }, queue: () => { P.tab = "queue"; },
      jump: () => P.go(+b.dataset.i), remove: () => P.remove(+b.dataset.i),
    }[b.dataset.a];
    if (act) { act(); P.draw(); }
  });
  box.addEventListener("input", e => {
    const t = e.target;
    if (t.dataset.a === "seek" && isFinite(P.audio.duration)) P.audio.currentTime = t.value / 1000 * P.audio.duration;
    if (t.dataset.a === "volume") P.audio.volume = t.value / 100;
  });

  let scrubbing = false;
  box.addEventListener("pointerdown", e => { if (e.target.dataset?.a === "seek") scrubbing = true; });
  for (const e of ["pointerup", "pointercancel", "touchend", "touchcancel"])
    window.addEventListener(e, () => { scrubbing = false; }, true);
  const q = s => box.querySelectorAll(s);
  const body = box.querySelector(".body");
  let bodyKey = "";
  // Reordering: hold the handle and drag. Works with a finger as well as a mouse.
  let drag = null;
  body.addEventListener("pointerdown", e => {
    const g = e.target.closest("[data-drag]");
    if (!g || e.button > 0) return;
    const row = g.parentElement;
    drag = { row, from: +g.dataset.drag, id: e.pointerId, g, scroll: 0 };
    g.setPointerCapture(e.pointerId);
    row.classList.add("drag");
    e.preventDefault();
  });
  const place = y => {
    const rows = [...body.querySelectorAll(".q")].filter(r => r !== drag.row);
    let before = null;
    for (const r of rows) {
      const b = r.getBoundingClientRect();
      if (y < b.top + b.height / 2) { before = r; break; }
    }
    if (before) { if (drag.row.nextSibling !== before) body.insertBefore(drag.row, before); }
    else if (body.lastChild !== drag.row) body.appendChild(drag.row);
  };
  body.addEventListener("pointermove", e => {
    if (!drag || e.pointerId !== drag.id) return;
    place(e.clientY);
    const b = body.getBoundingClientRect();
    drag.scroll = e.clientY < b.top + 40 ? -8 : e.clientY > b.bottom - 40 ? 8 : 0;
    drag.y = e.clientY;
  });
  setInterval(() => {
    if (drag && drag.scroll) { body.scrollTop += drag.scroll; place(drag.y); }
  }, 30);
  const drop = e => {
    if (!drag || e.pointerId !== drag.id) return;
    const to = [...body.querySelectorAll(".q")].indexOf(drag.row), from = drag.from;
    drag.row.classList.remove("drag");
    drag = null;
    bodyKey = "";
    P.move(from, to);
    P.draw();
  };
  body.addEventListener("pointerup", drop);
  body.addEventListener("pointercancel", drop);
  P.ui = () => {
    const t = P.current(), a = P.audio, live = t && P.loaded === t.id;
    box.querySelector(".bar").hidden = !t;
    box.querySelector(".full").classList.toggle("open", !!t && P.open);
    if (!t) return;
    const status = P.msg || (live ? "" : "Loading...");
    q('[data-f=title]').forEach(n => n.textContent = t.title);
    const credit = P.tab === "lyrics"
      ? (t.lyricist ? "Lyrics: " + t.lyricist : "")
      : (t.singers ? "Vocals: " + t.singers : "");
    q('[data-f=singers]').forEach(n => n.textContent = credit);
    const who = [t.singers && "Vocals: " + t.singers, t.composer && "Composer: " + t.composer].filter(Boolean).join("\n");
    q('[data-f=sub]').forEach(n => { n.textContent = status || who; n.title = who; });
    q('[data-f=msg]').forEach(n => n.textContent = status);
    q('[data-f=now]').forEach(n => n.textContent = fmt(live ? a.currentTime : 0));
    q('[data-f=len]').forEach(n => n.textContent = fmt(live ? a.duration : 0));
    if (!scrubbing) q('[data-a=seek]').forEach(n => n.value = live && a.duration ? a.currentTime / a.duration * 1000 : 0);
    const icon = live && !a.paused ? "pause" : "play";
    q('[data-a=toggle]').forEach(n => { if (n.dataset.icon !== icon) { n.dataset.icon = icon; n.innerHTML = svg(icon); } });
    const rep = P.mode === "one" ? "one" : "repeat";
    const label = { off: "Autoplay off", next: "Autoplay next song", one: "Repeat this song" }[P.mode];
    q('[data-a=mode]').forEach(n => {
      if (n.dataset.icon !== rep) { n.dataset.icon = rep; n.innerHTML = svg(rep); }
      n.classList.toggle("on", P.mode !== "off");
      n.title = label; n.setAttribute("aria-label", label);
    });
    q('[data-a=shuffle]').forEach(n => n.classList.toggle("on", P.shuffle));
    q('.tabs button').forEach(n => n.classList.toggle("on", n.dataset.a === P.tab));
    const key = P.tab + "|" + (P.tab === "lyrics" ? t.id + t.lyrics : P.index + ":" + P.queue.map(x => x.id).join(","));
    if (key === bodyKey) return;
    bodyKey = key;
    body.textContent = "";
    body.classList.toggle("fade", P.tab === "lyrics");
    if (P.tab === "lyrics") {
      const d = document.createElement("div");
      d.className = "lyrics";
      d.textContent = t.lyrics || "No lyrics added yet.";
      body.appendChild(d);
      body.scrollTop = 0;
    } else {
      P.queue.forEach((x, i) => {
        const row = document.createElement("div");
        row.className = "q" + (i === P.index ? " now" : "");
        const grip = document.createElement("div");
        grip.className = "grip"; grip.dataset.drag = i;
        grip.setAttribute("aria-label", "Drag to reorder");
        grip.innerHTML = svg("grip");
        row.appendChild(grip);
        const name = document.createElement("div");
        name.className = "name"; name.textContent = x.title;
        name.dataset.a = "jump"; name.dataset.i = i;
        row.appendChild(name);
        if (i !== P.index) {
          const rm = document.createElement("button");
          rm.dataset.a = "remove"; rm.dataset.i = i;
          rm.setAttribute("aria-label", "Remove from queue");
          rm.innerHTML = svg("x");
          row.appendChild(rm);
        }
        body.appendChild(row);
      });
    }
  };
}

export default function(component) {
  const { data, parentElement, setTriggerValue } = component;
  const P = engine();
  P.send = setTriggerValue;
  if (!parentElement.querySelector(".ssmw")) build(P, parentElement);
  if (data.file) P.receive(data.file);
  (data.commands || []).forEach(P.apply);
  P.pump();
  P.draw();
}
"""

_component = st.components.v2.component("music_player", css=_CSS, js=_JS)


def _on_need() -> None:
    request = st.session_state[_KEY].need
    if request:
        st.session_state[_WANTED] = int(request["id"])


def _publish(song_id: int, data: bytes) -> str:
    return runtime.get_instance().media_file_mgr.add(data, "audio/mpeg", f"ssmw-audio-{song_id}")


def _poll(loader: Loader, song_id: int) -> dict[str, Any] | None:
    """Start or check the load for song_id. Returns a reply once there is one to send."""
    jobs = st.session_state.setdefault(_JOBS, {})
    for other in [i for i, j in jobs.items() if i != song_id and j.done()]:
        del jobs[other]
    job = jobs.get(song_id)
    if job is None:
        job = jobs[song_id] = _downloads.submit(loader, song_id)
    sent = st.session_state.get(_SENT)
    if sent and sent[0] == song_id and time.monotonic() - sent[1] < _RESEND_AFTER:
        return None
    try:
        data = job.result(timeout=0.5)  # a song already on disk is answered right away
    except StillLoading:
        return None
    except Exception:
        logging.getLogger(__name__).exception("Could not load MP3 for song %s", song_id)
        del jobs[song_id]
        return {"id": song_id, "data": None, "error": True}
    del jobs[song_id]
    if not data:
        return {"id": song_id, "data": None}
    served = st.session_state.setdefault(_SERVED, {})
    served.pop(song_id, None)
    served[song_id] = data
    while len(served) > _KEEP:
        del served[next(iter(served))]
    return {"id": song_id, "data": _publish(song_id, data)}


@st.fragment
def _mount(loader: Loader) -> None:
    # Streamlit drops media files a rerun didn't ask for, so claim ours every time.
    for song_id, data in st.session_state.get(_SERVED, {}).items():
        _publish(song_id, data)
    wanted = st.session_state.pop(_WANTED, None)
    file = _poll(loader, wanted) if wanted is not None else None
    _component(
        key=_KEY,
        data={"commands": st.session_state.get(_COMMANDS, []), "file": file},
        on_need_change=_on_need,
        height=1,
    )
    # Only marked as sent once it got past _component, where a rerun can interrupt.
    if file and file.get("data"):
        st.session_state[_SENT] = (file["id"], time.monotonic())


def render(loader: Loader) -> None:
    """Draw the player. loader(song_id) returns MP3 bytes, or None if not allowed."""
    _mount(loader)


def _demo() -> None:
    st.title("Player test")
    files = st.file_uploader("Pick 2 or 3 of your MP3s", type="mp3", accept_multiple_files=True)
    files = files or []
    tracks = []
    for i, f in enumerate(files, start=1):
        title = f.name.rsplit(".", 1)[0]
        lyrics = st.text_area(f"Lyrics for {title} (optional)", key=f"lyrics_{f.file_id}")
        tracks.append({"id": i, "title": title, "singers": "Test", "lyrics": lyrics})
    left, right = st.columns(2)
    if left.button("Play", type="primary", disabled=not tracks):
        play(tracks)
    if right.button("Shuffle play", disabled=not tracks):
        play(tracks, shuffle=True)
    st.button("Rerun the app (music should NOT stop)")
    render(lambda i: files[i - 1].getvalue() if 0 < i <= len(files) else None)


if __name__ == "__main__":
    _demo()