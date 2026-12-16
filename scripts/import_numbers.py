"""One-time import of the Song Bank Planner spreadsheet into Neon.

    python3 scripts/import_numbers.py             # preview only, changes nothing
    python3 scripts/import_numbers.py --apply     # actually import

Put the .numbers file in the project folder first (it's gitignored), or pass its path.
Safe to run twice: songs already in the library are skipped. For those, only an
empty key, tempo or time signature is filled in from the sheet. Nothing is overwritten.
"""

import re
import sys
import tomllib
from datetime import date, datetime
from pathlib import Path

try:
    import psycopg
    from numbers_parser import Document
except ImportError as exc:
    sys.exit(f"Missing package: {exc.name}\nRun:  python3 -m pip install numbers-parser")

ROOT = Path(__file__).resolve().parents[1]
SHEET = "Full List"
STATUSES = {"WIP": "WIP", "DONE - L1": "DONE_L1", "DONE - L2": "DONE_L2",
            "RELEASED": "RELEASED", "DROPPED": "DROPPED"}
TAG_FIXES = {
    "lo-fi": ["Lo-Fi"], "jeebon much": ["Jibonmukhi"], "6-8": [], ":)": [],
    "sad romantic": ["Sad", "Romantic"], "royal romantic": ["Royal", "Romantic"],
    "bouncy cute romantic": ["Bouncy", "Cute", "Romantic"],
    "uplifting romantic": ["Uplifting", "Romantic"], "breezy romantic": ["Breezy", "Romantic"],
    "bright melancholy": ["Bright", "Melancholy"],
}
RELEASE_DATES = {"maa": date(2026, 5, 7)}


def text(value) -> str | None:
    value = str(value).strip() if value is not None else ""
    return value if value and value != "?" else None


def time_signature(value) -> str | None:
    # Numbers silently turned 4/4 into "4 April", 3/4 into "3 April", 7/8 into "7 August".
    if isinstance(value, datetime):
        return f"{value.day}/{value.month}"
    return text(value)


def tempo(value) -> int | None:
    if isinstance(value, (int, float)):
        return round(value)
    found = re.search(r"\d+", value or "")  # "170-171 bpm" -> 170
    return int(found.group()) if found else None


def tags(value) -> list[str]:
    out: list[str] = []
    for raw in (text(value) or "").split("|"):
        raw = " ".join(raw.split())
        if raw:
            out += TAG_FIXES.get(raw.lower(), [raw])
    return list(dict.fromkeys(out))


def match_key(title: str) -> str:
    """'Oh Saathiyaa' and 'oh saathiya' are the same song."""
    letters = re.sub(r"[^a-z0-9]", "", title.lower())
    return re.sub(r"(.)\1+", r"\1", letters)


def read_sheet(path: Path) -> list[dict]:
    table = Document(str(path)).sheets[SHEET].tables[0]
    rows = table.rows(values_only=True)
    header = [text(h) for h in rows[0]]
    songs: list[dict] = []
    for cells in rows[1:]:
        r = {h: v for h, v in zip(header, cells) if h}
        title, vocals = text(r["Song Title"]), text(r["Vocals"])
        if not title:
            if vocals and songs:  # a second singer on a row of their own
                songs[-1]["singers"] = ", ".join(filter(None, [songs[-1]["singers"], vocals]))
            continue
        comments = text(r["Comments"])
        lyricist = text(r["Lyrics"])
        songs.append({
            "title": title,
            "status": STATUSES[text(r["Status"]).upper()],
            "musical_key": text(r["Key"]),
            "tempo": tempo(r["Tempo (BPM)"]),
            "time_signature": time_signature(r["Time Signature"]),
            "composer": "Swastika - Sagnik",
            "singers": vocals,
            "lyricist": re.sub(r"\bAkash\b", "Aakash", lyricist) if lyricist else None,
            "music_producer": text(r["Production"]),
            "comments": comments,
            "release_note": text(r["Release Note"]),
            "release_date": RELEASE_DATES.get(title.lower()),
            "pitchable": "not for pitching" not in (comments or "").lower(),
            "tags": tags(r["Genre"]),
        })
    return songs


def find_sheet_file() -> Path:
    args = [a for a in sys.argv[1:] if a != "--apply"]
    if args:
        return Path(args[0]).expanduser()
    found = sorted(ROOT.glob("*.numbers"))
    if len(found) != 1:
        sys.exit(f"Put exactly one .numbers file in {ROOT}\n(found {len(found)}), or pass the path to it.")
    return found[0]


def main() -> None:
    apply = "--apply" in sys.argv
    songs = read_sheet(find_sheet_file())
    with open(ROOT / ".streamlit" / "secrets.toml", "rb") as f:
        url = tomllib.load(f)["database"]["url"]

    added = skipped = 0
    with psycopg.connect(url, prepare_threshold=None, connect_timeout=15) as conn:
        existing = {match_key(t): (i, t) for i, t in conn.execute("SELECT id, title FROM songs")}
        tag_ids = {n.lower(): i for i, n in conn.execute("SELECT id, name FROM tags")}
        for s in songs:
            found = existing.get(match_key(s["title"]))
            if found:
                skipped += 1
                print(f"  skip  {s['title']}  (already in your library as '{found[1]}')")
                if apply:
                    conn.execute(
                        """UPDATE songs SET musical_key = coalesce(musical_key, %s),
                                  tempo = coalesce(tempo, %s),
                                  time_signature = coalesce(time_signature, %s)
                           WHERE id = %s""",
                        (s["musical_key"], s["tempo"], s["time_signature"], found[0]),
                    )
                continue
            added += 1
            info = [s["status"].replace("DONE_", "Done "), s["time_signature"], s["musical_key"],
                    f"{s['tempo']} bpm" if s["tempo"] else None, s["singers"], ", ".join(s["tags"])]
            print(f"  add   {s['title']:<24} {' | '.join(x for x in info if x)}")
            if not apply:
                continue
            names = [k for k in s if k != "tags"]
            song_id = conn.execute(
                f"INSERT INTO songs ({', '.join(names)}) VALUES ({', '.join(['%s'] * len(names))}) RETURNING id",
                [s[k] for k in names],
            ).fetchone()[0]
            for name in s["tags"]:
                if name.lower() not in tag_ids:
                    tag_ids[name.lower()] = conn.execute(
                        "INSERT INTO tags (name) VALUES (%s) RETURNING id", (name,)).fetchone()[0]
                conn.execute("INSERT INTO song_tags (song_id, tag_id) VALUES (%s, %s)",
                             (song_id, tag_ids[name.lower()]))
    # Leaving the block commits everything at once; any error above rolls all of it back.

    print(f"\n{len(songs)} songs in the sheet: {added} {'added' if apply else 'to add'}, {skipped} already there.")
    if not apply:
        print("That was a preview, nothing has changed. Run again with --apply to import.")


if __name__ == "__main__":
    main()