-- Run once on a database created before this index existed.
DROP INDEX IF EXISTS deliveries_pending_idx;
CREATE INDEX IF NOT EXISTS deliveries_claim_idx
    ON deliveries (next_attempt_at, id)
    WHERE status IN ('pending', 'processing');
