BEGIN;

-- Copies computed from jobs, job_skills and locations. The API computes these
-- numbers live, so nothing reads them. No source data is removed.
DROP MATERIALIZED VIEW IF EXISTS public.mv_tech_jobs;
DROP TABLE IF EXISTS public.skill_trends;
DROP TABLE IF EXISTS public.state_job_summary;

COMMIT;
