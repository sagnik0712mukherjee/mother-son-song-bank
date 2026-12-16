-- Swastika & Sagnik's Music World
-- Run once in Neon > SQL Editor. Safe to run again.

BEGIN;

CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS songs (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title               TEXT        NOT NULL CHECK (btrim(title) <> ''),
    status              TEXT        NOT NULL DEFAULT 'WIP'
                        CHECK (status IN ('DROPPED', 'WIP', 'DONE_L1', 'DONE_L2', 'RELEASED')),

    musical_key         TEXT,
    tempo               INTEGER     CHECK (tempo BETWEEN 20 AND 400),
    time_signature      TEXT,

    composer            TEXT        NOT NULL DEFAULT 'Swastika - Sagnik',
    singers             TEXT,
    lyricist            TEXT,
    music_arranger      TEXT,
    music_producer      TEXT,
    recording_engineer  TEXT,
    mix_master_engineer TEXT,

    music_label         TEXT,
    production_house    TEXT,
    release_date        DATE,
    release_note        TEXT,

    lyrics              TEXT,
    comments            TEXT,
    pitchable           BOOLEAN     NOT NULL DEFAULT TRUE,
    my_reaction         SMALLINT    NOT NULL DEFAULT 0 CHECK (my_reaction IN (-1, 0, 1)),

    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Audio lives apart from songs, so listing and searching never pull MP3 bytes.
CREATE TABLE IF NOT EXISTS song_audio (
    song_id      BIGINT      PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
    filename     TEXT        NOT NULL,
    mime_type    TEXT        NOT NULL DEFAULT 'audio/mpeg',
    size_bytes   INTEGER     NOT NULL,
    duration_sec REAL,
    data         BYTEA       NOT NULL,
    uploaded_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE song_audio ALTER COLUMN data SET STORAGE EXTERNAL;

CREATE TABLE IF NOT EXISTS tags (
    id   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT   NOT NULL CHECK (btrim(name) <> '')
);
CREATE UNIQUE INDEX IF NOT EXISTS tags_name_unique ON tags (lower(btrim(name)));

CREATE TABLE IF NOT EXISTS song_tags (
    song_id BIGINT NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    tag_id  BIGINT NOT NULL REFERENCES tags(id)  ON DELETE CASCADE,
    PRIMARY KEY (song_id, tag_id)
);
CREATE INDEX IF NOT EXISTS song_tags_tag_idx ON song_tags (tag_id);

CREATE TABLE IF NOT EXISTS setlists (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       TEXT        NOT NULL CHECK (btrim(name) <> ''),
    notes      TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS setlist_songs (
    setlist_id BIGINT  NOT NULL REFERENCES setlists(id) ON DELETE CASCADE,
    song_id    BIGINT  NOT NULL REFERENCES songs(id)    ON DELETE CASCADE,
    position   INTEGER NOT NULL,
    PRIMARY KEY (setlist_id, song_id)
);
CREATE INDEX IF NOT EXISTS setlist_songs_order_idx ON setlist_songs (setlist_id, position);

-- A link opens exactly one thing: a setlist OR a single song.
CREATE TABLE IF NOT EXISTS share_links (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    token       TEXT        NOT NULL UNIQUE CHECK (length(token) >= 32),
    setlist_id  BIGINT      REFERENCES setlists(id) ON DELETE CASCADE,
    song_id     BIGINT      REFERENCES songs(id)    ON DELETE CASCADE,
    client_name TEXT        NOT NULL,
    show_lyrics BOOLEAN     NOT NULL DEFAULT FALSE,
    expires_at  TIMESTAMPTZ,
    revoked_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(setlist_id, song_id) = 1)
);

CREATE TABLE IF NOT EXISTS client_reactions (
    link_id    BIGINT      NOT NULL REFERENCES share_links(id) ON DELETE CASCADE,
    song_id    BIGINT      NOT NULL REFERENCES songs(id)       ON DELETE CASCADE,
    reaction   SMALLINT    NOT NULL CHECK (reaction IN (-1, 1)),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (link_id, song_id)
);

CREATE TABLE IF NOT EXISTS client_comments (
    id         BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    link_id    BIGINT      NOT NULL REFERENCES share_links(id) ON DELETE CASCADE,
    song_id    BIGINT      NOT NULL REFERENCES songs(id)       ON DELETE CASCADE,
    body       TEXT        NOT NULL CHECK (btrim(body) <> '' AND length(body) <= 2000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS client_comments_link_idx ON client_comments (link_id, song_id, created_at);

CREATE OR REPLACE FUNCTION touch_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

CREATE OR REPLACE TRIGGER songs_touch BEFORE UPDATE ON songs
    FOR EACH ROW
    WHEN ((to_jsonb(OLD) - 'my_reaction' - 'created_at' - 'updated_at') IS DISTINCT FROM (to_jsonb(NEW) - 'my_reaction' - 'created_at' - 'updated_at'))
    EXECUTE FUNCTION touch_updated_at();
CREATE OR REPLACE TRIGGER setlists_touch BEFORE UPDATE ON setlists
    FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

-- Folds common Hinglish spelling variants: Peeya = Piya, Dill = Dil, Jaldee = Jaldi.
CREATE OR REPLACE FUNCTION hinglish_norm(t TEXT) RETURNS TEXT
LANGUAGE sql IMMUTABLE AS $$
    SELECT regexp_replace(
             replace(replace(lower(coalesce(t, '')), 'ee', 'i'), 'oo', 'u'),
             '([a-z])\1+', '\1', 'g')
$$;

-- Full-text search over title, tags, credits and lyrics, with typo tolerance.
-- Every word typed must match something. Private comments are not searched.
CREATE OR REPLACE FUNCTION search_songs(q TEXT)
RETURNS TABLE (song_id BIGINT, rank REAL)
LANGUAGE sql STABLE AS $$
    WITH words AS (
        SELECT w
        FROM regexp_split_to_table(hinglish_norm(q), '[[:space:][:punct:]]+') AS w
        WHERE w <> ''
    ),
    docs AS (
        SELECT s.id,
               hinglish_norm(s.title) AS title,
               hinglish_norm(concat_ws(' ', t.names, s.composer, s.singers, s.lyricist,
                   s.music_arranger, s.music_producer, s.recording_engineer,
                   s.mix_master_engineer, s.music_label, s.production_house,
                   s.musical_key)) AS info,
               hinglish_norm(s.lyrics) AS lyrics
        FROM songs s
        LEFT JOIN LATERAL (
            SELECT string_agg(tg.name, ' ') AS names
            FROM song_tags st JOIN tags tg ON tg.id = st.tag_id
            WHERE st.song_id = s.id
        ) t ON TRUE
    ),
    scored AS (
        SELECT d.id, w.w,
               greatest(
                   CASE WHEN to_tsvector('simple', d.title)  @@ to_tsquery('simple', quote_literal(w.w) || ':*') THEN 1.0 ELSE 0 END,
                   CASE WHEN to_tsvector('simple', d.info)   @@ to_tsquery('simple', quote_literal(w.w) || ':*') THEN 0.6 ELSE 0 END,
                   CASE WHEN to_tsvector('simple', d.lyrics) @@ to_tsquery('simple', quote_literal(w.w) || ':*') THEN 0.3 ELSE 0 END,
                   CASE WHEN length(w.w) >= 4 AND word_similarity(w.w, d.title) >= 0.5
                        THEN word_similarity(w.w, d.title) * 0.8 ELSE 0 END
               ) AS score
        FROM docs d CROSS JOIN words w
    )
    SELECT id, sum(score)::REAL
    FROM scored
    GROUP BY id
    HAVING bool_and(score > 0)
    ORDER BY 2 DESC
$$;

COMMIT;