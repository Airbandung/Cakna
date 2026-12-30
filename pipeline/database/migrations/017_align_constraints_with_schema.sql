BEGIN;

-- Bring databases created before schema.sql in line with its constraints and
-- indexes. No rows are changed; a row that breaks a rule aborts the migration.
-- Safe to rerun: each constraint is dropped under its old and new names first.
SET LOCAL lock_timeout = '10s';

-- Company names are intentionally not unique (see schema.sql).
ALTER TABLE public.companies
    DROP CONSTRAINT IF EXISTS companies_name_key,
    DROP CONSTRAINT IF EXISTS companies_registration_country_format_ck,
    ADD CONSTRAINT companies_registration_country_format_ck
        CHECK (registration_country IS NULL OR registration_country ~ '^[A-Z]{2}$');

ALTER TABLE public.locations
    DROP CONSTRAINT IF EXISTS locations_city_state_country_key,
    DROP CONSTRAINT IF EXISTS locations_natural_key_uq,
    DROP CONSTRAINT IF EXISTS locations_geographic_coordinates_ck,
    ADD CONSTRAINT locations_natural_key_uq
        UNIQUE NULLS NOT DISTINCT (city, district, locality, state, country),
    ADD CONSTRAINT locations_geographic_coordinates_ck
        CHECK (
            (latitude IS NULL OR latitude BETWEEN -90 AND 90)
            AND (longitude IS NULL OR longitude BETWEEN -180 AND 180)
        );

ALTER TABLE public.malaysia_geo_reference
    DROP CONSTRAINT IF EXISTS malaysia_geo_reference_name_type_parent_name_key,
    DROP CONSTRAINT IF EXISTS malaysia_geo_reference_name_type_parent_uq,
    DROP CONSTRAINT IF EXISTS malaysia_geo_reference_coordinates_ck,
    ADD CONSTRAINT malaysia_geo_reference_name_type_parent_uq
        UNIQUE (name, type, parent_name),
    ADD CONSTRAINT malaysia_geo_reference_coordinates_ck
        CHECK (
            (latitude IS NULL OR latitude BETWEEN -90 AND 90)
            AND (longitude IS NULL OR longitude BETWEEN -180 AND 180)
        );

ALTER TABLE public.location_aliases
    ALTER COLUMN geo_id SET NOT NULL,
    DROP CONSTRAINT IF EXISTS location_aliases_geo_id_fkey,
    DROP CONSTRAINT IF EXISTS location_aliases_geo_fk,
    ADD CONSTRAINT location_aliases_geo_fk
        FOREIGN KEY (geo_id) REFERENCES public.malaysia_geo_reference(geo_id)
        ON DELETE RESTRICT;

ALTER TABLE public.location_mapping
    ALTER COLUMN verified SET NOT NULL,
    DROP CONSTRAINT IF EXISTS location_mapping_geo_fk,
    ADD CONSTRAINT location_mapping_geo_fk
        FOREIGN KEY (geo_id) REFERENCES public.malaysia_geo_reference(geo_id)
        ON DELETE RESTRICT;

ALTER TABLE public.raw_jobs
    DROP CONSTRAINT IF EXISTS raw_jobs_source_external_job_id_key,
    DROP CONSTRAINT IF EXISTS raw_jobs_source_external_id_uq,
    ADD CONSTRAINT raw_jobs_source_external_id_uq UNIQUE (source, external_job_id);

ALTER TABLE public.jobs
    ALTER COLUMN raw_job_id SET NOT NULL,
    ALTER COLUMN source SET NOT NULL,
    ALTER COLUMN external_job_id SET NOT NULL,
    DROP CONSTRAINT IF EXISTS jobs_source_external_job_id_key,
    DROP CONSTRAINT IF EXISTS jobs_source_external_id_uq,
    DROP CONSTRAINT IF EXISTS jobs_raw_job_id_key,
    DROP CONSTRAINT IF EXISTS jobs_raw_job_id_fkey,
    DROP CONSTRAINT IF EXISTS jobs_raw_job_fk,
    DROP CONSTRAINT IF EXISTS jobs_company_id_fkey,
    DROP CONSTRAINT IF EXISTS jobs_company_fk,
    DROP CONSTRAINT IF EXISTS jobs_location_id_fkey,
    DROP CONSTRAINT IF EXISTS jobs_location_fk,
    ADD CONSTRAINT jobs_source_external_id_uq UNIQUE (source, external_job_id),
    ADD CONSTRAINT jobs_raw_job_id_key UNIQUE (raw_job_id),
    ADD CONSTRAINT jobs_raw_job_fk
        FOREIGN KEY (raw_job_id) REFERENCES public.raw_jobs(raw_job_id)
        ON DELETE RESTRICT,
    ADD CONSTRAINT jobs_company_fk
        FOREIGN KEY (company_id) REFERENCES public.companies(company_id),
    ADD CONSTRAINT jobs_location_fk
        FOREIGN KEY (location_id) REFERENCES public.locations(location_id);

-- Allow secondary roles; uq_job_role_primary still limits each job to one primary.
ALTER TABLE public.job_role_mapping
    ALTER COLUMN role_id SET NOT NULL,
    DROP CONSTRAINT IF EXISTS job_role_mapping_pkey,
    DROP CONSTRAINT IF EXISTS job_role_mapping_job_id_fkey,
    DROP CONSTRAINT IF EXISTS job_role_mapping_job_fk,
    DROP CONSTRAINT IF EXISTS job_role_mapping_role_id_fkey,
    DROP CONSTRAINT IF EXISTS job_role_mapping_role_fk,
    DROP CONSTRAINT IF EXISTS job_role_mapping_confidence_ck,
    ADD CONSTRAINT job_role_mapping_pkey PRIMARY KEY (job_id, role_id),
    ADD CONSTRAINT job_role_mapping_job_fk
        FOREIGN KEY (job_id) REFERENCES public.jobs(job_id) ON DELETE CASCADE,
    ADD CONSTRAINT job_role_mapping_role_fk
        FOREIGN KEY (role_id) REFERENCES public.job_roles(role_id) ON DELETE RESTRICT,
    ADD CONSTRAINT job_role_mapping_confidence_ck
        CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1);

ALTER TABLE public.job_skills
    DROP CONSTRAINT IF EXISTS job_skills_job_id_fkey,
    DROP CONSTRAINT IF EXISTS job_skills_job_fk,
    DROP CONSTRAINT IF EXISTS job_skills_skill_id_fkey,
    DROP CONSTRAINT IF EXISTS job_skills_skill_fk,
    ADD CONSTRAINT job_skills_job_fk
        FOREIGN KEY (job_id) REFERENCES public.jobs(job_id) ON DELETE CASCADE,
    ADD CONSTRAINT job_skills_skill_fk
        FOREIGN KEY (skill_id) REFERENCES public.skills(skill_id) ON DELETE CASCADE;

ALTER TABLE public.job_benefits
    DROP CONSTRAINT IF EXISTS job_benefits_job_id_fkey,
    DROP CONSTRAINT IF EXISTS job_benefits_job_fk,
    DROP CONSTRAINT IF EXISTS job_benefits_benefit_id_fkey,
    DROP CONSTRAINT IF EXISTS job_benefits_benefit_fk,
    ADD CONSTRAINT job_benefits_job_fk
        FOREIGN KEY (job_id) REFERENCES public.jobs(job_id) ON DELETE CASCADE,
    ADD CONSTRAINT job_benefits_benefit_fk
        FOREIGN KEY (benefit_id) REFERENCES public.benefits(benefit_id) ON DELETE CASCADE;

ALTER TABLE public.job_statistics
    DROP CONSTRAINT IF EXISTS job_statistics_total_jobs_ck,
    DROP CONSTRAINT IF EXISTS job_statistics_average_salary_ck,
    DROP CONSTRAINT IF EXISTS job_statistics_salary_currency_format_ck,
    ADD CONSTRAINT job_statistics_total_jobs_ck
        CHECK (total_jobs IS NULL OR total_jobs >= 0),
    ADD CONSTRAINT job_statistics_average_salary_ck
        CHECK (average_salary IS NULL OR average_salary >= 0),
    ADD CONSTRAINT job_statistics_salary_currency_format_ck
        CHECK (salary_currency IS NULL OR salary_currency ~ '^[A-Z]{3}$');

ALTER TABLE public.skill_trends
    ALTER COLUMN skill_id SET NOT NULL,
    ALTER COLUMN month SET NOT NULL,
    ALTER COLUMN demand_count SET NOT NULL,
    DROP CONSTRAINT IF EXISTS unique_skill_month,
    DROP CONSTRAINT IF EXISTS skill_trends_skill_month_uq,
    DROP CONSTRAINT IF EXISTS skill_trends_skill_id_fkey,
    DROP CONSTRAINT IF EXISTS skill_trends_skill_fk,
    DROP CONSTRAINT IF EXISTS skill_trends_demand_count_ck,
    ADD CONSTRAINT skill_trends_skill_month_uq UNIQUE (skill_id, month),
    ADD CONSTRAINT skill_trends_skill_fk
        FOREIGN KEY (skill_id) REFERENCES public.skills(skill_id) ON DELETE RESTRICT,
    ADD CONSTRAINT skill_trends_demand_count_ck CHECK (demand_count >= 0);

ALTER TABLE public.state_job_summary
    DROP CONSTRAINT IF EXISTS state_job_summary_total_jobs_ck,
    ADD CONSTRAINT state_job_summary_total_jobs_ck CHECK (total_jobs >= 0);

-- Duplicates the index behind skills_name_key.
DROP INDEX IF EXISTS public.idx_skills_name;

CREATE INDEX IF NOT EXISTS idx_raw_jobs_pending
    ON public.raw_jobs (scraped_at) WHERE processing_status = 'pending';
CREATE INDEX IF NOT EXISTS idx_job_role_mapping_role
    ON public.job_role_mapping (role_id);
CREATE INDEX IF NOT EXISTS idx_job_skills_skill
    ON public.job_skills (skill_id);
CREATE INDEX IF NOT EXISTS idx_job_benefits_benefit
    ON public.job_benefits (benefit_id);
CREATE INDEX IF NOT EXISTS idx_location_aliases_geo
    ON public.location_aliases (geo_id);
CREATE INDEX IF NOT EXISTS idx_location_mapping_geo
    ON public.location_mapping (geo_id);

COMMIT;
