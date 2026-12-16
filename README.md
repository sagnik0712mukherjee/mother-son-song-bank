# Swastika & Sagnik's Music World

A private home for the songs of a mother-son composer duo: catalogue, play, organise and pitch.

Built with Python, Streamlit and Neon (Postgres).

## What it does

- **Library** with search, tags, and filters for status, key, singer and tempo range
- **Player** with queue, shuffle, lyrics view, and three autoplay modes (off, next song, repeat this song)
- **Sorting** on every song list: newest, oldest, A to Z, Z to A, tempo slow to fast or fast to slow
- **Statuses**: Dropped, WIP, Done - L1, Done - L2, Released
- **Released** songs with full release credits, YouTube / YT Music / Spotify links and thumbnails
- **Setlists** per client, shareable as a private link with no login
- **Client feedback**: clients can like, dislike and comment on each song; only the owner sees everyone's feedback
- **Pitch mode**: a stripped-down view for showing songs in a room
- **Owner passcode**: client links open without it, everything else needs it
- **Backup** download from Settings

## Project structure

```
app.py                      Entry point and navigation
components/player/          The music player
core/auth.py                Owner passcode
core/links.py               Released-song links and thumbnails
db/connection.py            Neon connection pool and query helpers
db/songs.py                 Songs and MP3 uploads
db/tags.py                  Tags
db/setlists.py              Setlists (database queries)
db/shares.py                Client links, reactions, comments
db/audio_cache.py           Local disk cache for MP3s
db/schema.sql               Database schema
views/                      One file per screen
views/setlists.py           Setlists (the screen, not the queries)
ui/theme.css                Styling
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
- MP3s are stored in Neon (max 30 MB per file) and cached on disk in `.audio_cache/`. The cache is safe to delete.
- Timestamps in the database are stored in UTC. When editing one by hand, include the IST offset: `'2026-12-16 16:30:00+05:30'`.
- Edits made directly in Neon can take up to 5 minutes to show in the app. Restart or reboot the app to see them at once.
- Shared songs have no download button, but anything that plays in a browser can be captured by a determined listener. Share accordingly.