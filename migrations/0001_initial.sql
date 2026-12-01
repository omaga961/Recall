-- 0001: users, decks, cards, reviews (spec §9).
-- Every user-owned row is reachable from users.id, and every foreign key cascades, so deleting
-- a user removes all of their data in one statement.

CREATE TABLE users (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email             TEXT NOT NULL UNIQUE
                      CHECK (email = lower(email) AND char_length(email) BETWEEN 3 AND 254),
    password_hash     TEXT NOT NULL,          -- the Argon2id string, never the password
    timezone          TEXT NOT NULL DEFAULT 'UTC',
    new_cards_per_day INTEGER NOT NULL DEFAULT 20 CHECK (new_cards_per_day BETWEEN 0 AND 100),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE decks (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name        TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80 AND btrim(name) <> ''),
    description TEXT NOT NULL DEFAULT '' CHECK (char_length(description) <= 300),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Deck names are unique per user, ignoring case (D4). The index leads with user_id, so it also
-- serves "all decks of this user" lookups; no separate user_id index is needed.
CREATE UNIQUE INDEX decks_user_lower_name_uq ON decks (user_id, lower(name));

CREATE TABLE cards (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    deck_id       BIGINT NOT NULL REFERENCES decks (id) ON DELETE CASCADE,
    front         TEXT NOT NULL CHECK (char_length(front) BETWEEN 1 AND 500),
    back          TEXT NOT NULL CHECK (char_length(back) BETWEEN 1 AND 2000),
    hint          TEXT NULL CHECK (hint IS NULL OR char_length(hint) <= 200),
    -- Scheduling state. The defaults live here, not only in Python (F3).
    ease          NUMERIC(4, 2) NOT NULL DEFAULT 2.50 CHECK (ease >= 1.30),
    interval_days INTEGER NOT NULL DEFAULT 0 CHECK (interval_days BETWEEN 0 AND 365),
    repetitions   INTEGER NOT NULL DEFAULT 0 CHECK (repetitions >= 0),
    lapses        INTEGER NOT NULL DEFAULT 0 CHECK (lapses >= 0),
    due_on        DATE NULL,                  -- NULL = new, never studied; else the user's local date
    version       INTEGER NOT NULL DEFAULT 1, -- +1 on every review; a stale version gets a 409
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- The (deck_id, due_on) index arrives separately in 0004, so EXPLAIN can be compared before/after.

-- Append-only log: one row per grade pressed.
CREATE TABLE reviews (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    card_id        BIGINT NOT NULL REFERENCES cards (id) ON DELETE CASCADE,
    grade          TEXT NOT NULL CHECK (grade IN ('again', 'hard', 'good', 'easy')),
    was_new        BOOLEAN NOT NULL,          -- true for the card's first-ever review
    ease_after     NUMERIC(4, 2) NOT NULL,
    interval_after INTEGER NOT NULL,
    reviewed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    local_date     DATE NOT NULL              -- the user's local date at review time (streaks, chart)
);
CREATE INDEX reviews_card_id_idx ON reviews (card_id);
CREATE INDEX reviews_reviewed_at_idx ON reviews (reviewed_at);
CREATE INDEX reviews_local_date_idx ON reviews (local_date);
