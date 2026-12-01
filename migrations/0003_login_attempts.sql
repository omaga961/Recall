-- 0003: login attempts for the brute-force lock-out (F1).
-- Keyed by email, not user id, because failed logins can be for emails that don't exist.
-- Stored in the database rather than memory so a restart doesn't reset the lock-out.

CREATE TABLE login_attempts (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email        TEXT NOT NULL,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    succeeded    BOOLEAN NOT NULL
);
CREATE INDEX login_attempts_email_time_idx ON login_attempts (email, attempted_at DESC);
