# Swastika & Sagnik's Music World

A private home for the songs of a mother-son composer duo: catalogue, play, organise and pitch.

Built with Python, Streamlit and Neon (Postgres).

## What it does

- **Catalogue** songs with audio, lyrics, credits, key, tempo, time signature, voice (male, female or duet), tags and status
- **My Favs**, a personal playlist that fills itself with every song you like
- **Find** songs by searching, filtering and sorting
- **Play** songs on laptop or phone, with a queue, shuffle and autoplay
- **Track** each song from WIP through to Released, including release credits and streaming-platform links
- **Organise** songs into setlists for different clients
- **Share** a song or a setlist through a link that needs no login, and see each client's likes, dislikes and comments
- **Pitch** songs in person from a restricted view of the library
- **Protect** the owner side with a passcode, and download a backup from Settings

## Project structure

```
app.py                      Entry point and navigation
components/player/          The music player
core/auth.py                Owner passcode
core/links.py               Released-song links
db/connection.py            Neon connection pool and query helpers
db/songs.py                 Songs and MP3 uploads
db/tags.py                  Tags
db/setlists.py              Setlists (database queries)
db/shares.py                Client links, reactions, comments
db/audio_cache.py           Local disk cache for MP3s
db/schema.sql               Database schema
views/                      One file per screen
views/setlists.py           Setlists (the screen, not the queries)
ui/theme.css                App-wide styles
assets/logo.png             Logo
scripts/import_numbers.py   One-time import from the old Numbers sheet
```

## Run locally

1. Install the packages:

   ```bash
   pip install -r requirements.txt
   ```

2. Create a Neon project and run `db/schema.sql` once in its SQL Editor. Columns added later are created by the app on startup.

3. Create `.streamlit/secrets.toml`:

   ```toml
   [database]
   url = "postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require"

   [auth]
   passcode = "your-passcode"
   cookie_secret = "a-long-random-string"

   [app]
   base_url = "http://localhost:8501"
   ```

4. Start it:

   ```bash
   streamlit run app.py
   ```

## Deploy on Streamlit Community Cloud

1. Push the code to GitHub. `secrets.toml` is gitignored and must stay that way.
2. Go to https://share.streamlit.io and click **Create app**, then deploy from GitHub.
3. Set:
   - Repository: this repo
   - Branch: `main`
   - Main file path: `app.py`
   - App URL: `swasnikz-music-world`
4. Open **Advanced settings**, pick Python 3.13, and paste the full contents of your `secrets.toml` into **Secrets**, with one change:

   ```toml
   [app]
   base_url = "https://swasnikz-music-world.streamlit.app"
   ```

5. Deploy.
6. The app must be **public** for client links to open without a login. Your library stays behind the passcode.

After this, every push to `main` updates the live app.

## Notes

- `base_url` is what client share links are built from. If the app's address changes, change it in the Secrets.
- MP3s are stored in Neon (max 30 MB per file), cached on disk in `.audio_cache/` and streamed to the browser. The cache is safe to delete.
- Audio streaming uses Streamlit's internal media file manager (`components/player/player.py`). If playback breaks after a Streamlit upgrade, check there first.
- Timestamps in the database are stored in UTC. When editing one by hand, include the IST offset: `'2026-12-16 16:30:00+05:30'`.
- Edits made directly in Neon can take up to 5 minutes to show in the app. Restart or reboot the app to see them at once.
- Shared songs have no download button, but anything that plays in a browser can be captured by a determined listener. Share accordingly.