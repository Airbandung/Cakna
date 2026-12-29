BEGIN;

CREATE INDEX IF NOT EXISTS idx_job_role_mapping_primary_tech
    ON public.job_role_mapping (role_id, job_id)
    WHERE role_type = 'primary' AND confidence = 1.0;

DROP MATERIALIZED VIEW IF EXISTS public.mv_tech_jobs;

CREATE MATERIALIZED VIEW public.mv_tech_jobs AS
WITH url_deduped_tech_jobs AS (
    SELECT
        j.job_id,
        j.title,
        j.company_id,
        j.location_id,
        j.source,
        j.posted_at,
        roles.name AS role_name,
        ROW_NUMBER() OVER (
            PARTITION BY CASE
                WHEN j.url IS NOT NULL AND BTRIM(j.url) <> ''
                    THEN 'url:' || LOWER(BTRIM(j.url))
                ELSE 'id:' || CAST(j.job_id AS TEXT)
            END
            ORDER BY j.posted_at DESC NULLS LAST, j.job_id DESC
        ) AS url_row_num
    FROM public.jobs j
    JOIN public.job_role_mapping mapping ON mapping.job_id = j.job_id
    JOIN public.job_roles roles ON roles.role_id = mapping.role_id
    JOIN public.role_catalog rc ON rc.role_id = roles.role_id
    WHERE mapping.role_type = 'primary'
      AND mapping.confidence = 1.0
      AND rc.is_tech = TRUE
),
composite_deduped_tech_jobs AS (
    SELECT
        j.job_id,
        j.location_id,
        j.source,
        j.posted_at,
        j.role_name,
        ROW_NUMBER() OVER (
            PARTITION BY CASE
                WHEN j.title IS NOT NULL
                     AND BTRIM(j.title) <> ''
                     AND j.company_id IS NOT NULL
                     AND j.location_id IS NOT NULL
                    THEN 'job:' || LOWER(BTRIM(j.title))
                         || '|' || CAST(j.company_id AS TEXT)
                         || '|' || CAST(j.location_id AS TEXT)
                ELSE 'id:' || CAST(j.job_id AS TEXT)
            END
            ORDER BY j.posted_at DESC NULLS LAST, j.job_id DESC
        ) AS job_row_num
    FROM url_deduped_tech_jobs j
    WHERE j.url_row_num = 1
)
SELECT
    job_id,
    location_id,
    source,
    posted_at,
    role_name
FROM composite_deduped_tech_jobs
WHERE job_row_num = 1;

CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_tech_jobs_job_id
    ON public.mv_tech_jobs (job_id);

CREATE INDEX IF NOT EXISTS idx_mv_tech_jobs_source_posted
    ON public.mv_tech_jobs (LOWER(COALESCE(source, '')), posted_at DESC NULLS LAST);

COMMIT;
