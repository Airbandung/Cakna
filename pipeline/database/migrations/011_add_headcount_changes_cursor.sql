BEGIN;

ALTER TABLE public.headcount_sync_state
    ADD COLUMN IF NOT EXISTS changes_cursor TEXT,
    ADD COLUMN IF NOT EXISTS changes_query TEXT,
    ADD COLUMN IF NOT EXISTS changes_last_event_at TIMESTAMP WITH TIME ZONE;

COMMIT;
