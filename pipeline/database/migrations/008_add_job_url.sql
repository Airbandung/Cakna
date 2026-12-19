BEGIN;

ALTER TABLE public.jobs
    ADD COLUMN IF NOT EXISTS url TEXT;

UPDATE public.jobs AS jobs
SET url = NULLIF(BTRIM(raw_jobs.raw_data ->> 'url'), '')
FROM public.raw_jobs AS raw_jobs
WHERE jobs.raw_job_id = raw_jobs.raw_job_id
  AND jobs.url IS NULL
  AND NULLIF(BTRIM(raw_jobs.raw_data ->> 'url'), '') IS NOT NULL;

COMMIT;
