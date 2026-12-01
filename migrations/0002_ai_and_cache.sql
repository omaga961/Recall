-- 0002: AI generation log (daily quota + cost report) and the shared dictionary cache.

CREATE TABLE ai_generations (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id        BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    input_chars    INTEGER NOT NULL,          -- length only; the notes themselves are never stored
    cards_returned INTEGER NOT NULL DEFAULT 0,
    input_tokens   INTEGER NOT NULL DEFAULT 0,
    output_tokens  INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL CHECK (status IN ('ok', 'invalid_output', 'error'))
);
-- The quota query counts one user's rows inside a time window.
CREATE INDEX ai_generations_user_created_idx ON ai_generations (user_id, created_at);

-- Not per-user: dictionary data is public, so every user benefits from every lookup.
CREATE TABLE dictionary_cache (
    word       TEXT PRIMARY KEY CHECK (word = lower(word)),
    payload    JSONB NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
