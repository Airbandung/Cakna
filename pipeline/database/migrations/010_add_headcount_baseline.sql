BEGIN;

CREATE TABLE IF NOT EXISTS public.headcount_baseline_state (
    scope TEXT PRIMARY KEY,
    query TEXT NOT NULL,
    page_size INTEGER NOT NULL CHECK (page_size > 0),
    started_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    next_cursor TEXT,
    complete BOOLEAN NOT NULL DEFAULT FALSE,
    blocked_reason TEXT
);

CREATE TABLE IF NOT EXISTS public.headcount_baseline_pages (
    page_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scope TEXT NOT NULL REFERENCES public.headcount_baseline_state(scope),
    request_cursor TEXT,
    next_cursor TEXT,
    payload JSONB NOT NULL,
    review JSONB NOT NULL DEFAULT '[]'::jsonb,
    processed_at TIMESTAMP WITH TIME ZONE,
    UNIQUE NULLS NOT DISTINCT (scope, request_cursor)
);

COMMIT;
