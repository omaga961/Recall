-- 0004: the study queue filters on exactly (deck_id, due_on). Compare EXPLAIN on the queue
-- query before and after this index; the result is recorded in DECISIONS.md.

CREATE INDEX cards_deck_due_idx ON cards (deck_id, due_on);
