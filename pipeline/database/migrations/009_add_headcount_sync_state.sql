BEGIN;

CREATE TABLE IF NOT EXISTS public.headcount_sync_state (
    scope TEXT PRIMARY KEY,
    query TEXT NOT NULL,
    last_successful_until TIMESTAMP WITH TIME ZONE NOT NULL
);

COMMIT;
