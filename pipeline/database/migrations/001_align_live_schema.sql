BEGIN;

-- Preserve data, add canonical target columns, and repair data that would
-- violate new target constraints.

ALTER TABLE public.companies
    ADD COLUMN IF NOT EXISTS registration_number VARCHAR(50),
    ADD COLUMN IF NOT EXISTS registration_country VARCHAR(2);

ALTER TABLE public.jobs
    ADD COLUMN IF NOT EXISTS salary_currency VARCHAR(3);

ALTER TABLE public.job_statistics
    ADD COLUMN IF NOT EXISTS salary_currency VARCHAR(3);

ALTER TABLE public.job_role_mapping
    ADD COLUMN IF NOT EXISTS role_type VARCHAR(20),
    ADD COLUMN IF NOT EXISTS role_id BIGINT;

UPDATE public.job_role_mapping
SET role_type = 'primary'
WHERE role_type IS NULL;

ALTER TABLE public.job_role_mapping
    ALTER COLUMN role_type SET NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'job_role_mapping_role_type_ck'
          AND conrelid = 'public.job_role_mapping'::regclass
    ) THEN
        ALTER TABLE public.job_role_mapping
            ADD CONSTRAINT job_role_mapping_role_type_ck
            CHECK (role_type IN ('primary', 'secondary'));
    END IF;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_job_role_primary
    ON public.job_role_mapping (job_id)
    WHERE role_type = 'primary';

CREATE TABLE IF NOT EXISTS public.job_requirements (
    job_id BIGINT NOT NULL,
    requirement_type VARCHAR(20) NOT NULL,
    requirement_value VARCHAR(100) NOT NULL,
    requirement_status VARCHAR(20) NOT NULL,
    evidence TEXT NOT NULL,
    CONSTRAINT job_requirements_pkey
        PRIMARY KEY (job_id, requirement_type, requirement_value),
    CONSTRAINT job_requirements_job_fk
        FOREIGN KEY (job_id)
        REFERENCES public.jobs(job_id)
        ON DELETE CASCADE,
    CONSTRAINT job_requirements_type_ck
        CHECK (requirement_type IN ('language', 'education')),
    CONSTRAINT job_requirements_status_ck
        CHECK (requirement_status IN ('required', 'preferred', 'unclear'))
);

CREATE INDEX IF NOT EXISTS idx_job_requirements_lookup
    ON public.job_requirements
        (requirement_type, requirement_value, requirement_status);

-- Invalid reversed ranges from the source/parser cannot be trusted as ranges.
UPDATE public.jobs
SET
    salary_min = NULL,
    salary_max = NULL
WHERE salary_min IS NOT NULL
  AND salary_max IS NOT NULL
  AND salary_min > salary_max;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'jobs_salary_range_ck'
          AND conrelid = 'public.jobs'::regclass
    ) THEN
        ALTER TABLE public.jobs
            ADD CONSTRAINT jobs_salary_range_ck
            CHECK (
                salary_min IS NULL
                OR salary_max IS NULL
                OR salary_min <= salary_max
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'jobs_salary_currency_format_ck'
          AND conrelid = 'public.jobs'::regclass
    ) THEN
        ALTER TABLE public.jobs
            ADD CONSTRAINT jobs_salary_currency_format_ck
            CHECK (
                salary_currency IS NULL
                OR salary_currency ~ '^[A-Z]{3}$'
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'jobs_experience_years_ck'
          AND conrelid = 'public.jobs'::regclass
    ) THEN
        ALTER TABLE public.jobs
            ADD CONSTRAINT jobs_experience_years_ck
            CHECK (
                required_experience_years IS NULL
                OR required_experience_years >= 0
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'jobs_expiry_after_posting_ck'
          AND conrelid = 'public.jobs'::regclass
    ) THEN
        ALTER TABLE public.jobs
            ADD CONSTRAINT jobs_expiry_after_posting_ck
            CHECK (
                expired_at IS NULL
                OR posted_at IS NULL
                OR expired_at >= posted_at
            );
    END IF;
END
$$;

ALTER TABLE public.raw_jobs
    ALTER COLUMN processing_status SET NOT NULL;

ALTER TABLE public.benefits
    ALTER COLUMN name SET NOT NULL;

COMMIT;
