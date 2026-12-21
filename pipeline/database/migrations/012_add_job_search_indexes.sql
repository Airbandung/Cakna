BEGIN;

CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;

ALTER TABLE public.jobs
    ADD COLUMN IF NOT EXISTS search_vector tsvector
    GENERATED ALWAYS AS (
        setweight(to_tsvector('english', COALESCE(title, '')), 'A') ||
        setweight(to_tsvector('english', COALESCE(description, '')), 'B')
    ) STORED;

CREATE INDEX IF NOT EXISTS idx_jobs_search_vector
    ON public.jobs
    USING GIN (search_vector);

CREATE INDEX IF NOT EXISTS idx_jobs_title_trgm
    ON public.jobs
    USING GIN (title gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_companies_name_trgm
    ON public.companies
    USING GIN (name gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_jobs_source_posted_at
    ON public.jobs (source, posted_at DESC);

CREATE INDEX IF NOT EXISTS idx_jobs_posted_at_desc
    ON public.jobs (posted_at DESC NULLS LAST, job_id DESC);

COMMIT;
