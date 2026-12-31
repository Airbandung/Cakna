BEGIN;

-- Fail fast instead of blocking the API behind a long-running query.
SET LOCAL lock_timeout = '10s';

-- Never read by the application. location_mapping was derived from raw_jobs.
DROP TABLE IF EXISTS public.job_statistics;
DROP TABLE IF EXISTS public.location_mapping;

-- Never filled by the current pipeline.
ALTER TABLE public.companies
    DROP COLUMN IF EXISTS website_url,
    DROP COLUMN IF EXISTS logo_url,
    DROP COLUMN IF EXISTS registration_number,
    DROP COLUMN IF EXISTS registration_country;
ALTER TABLE public.jobs
    DROP COLUMN IF EXISTS visa_sponsorship;
ALTER TABLE public.headcount_sync_state
    DROP COLUMN IF EXISTS changes_cursor,
    DROP COLUMN IF EXISTS changes_query,
    DROP COLUMN IF EXISTS changes_last_event_at;

COMMIT;
