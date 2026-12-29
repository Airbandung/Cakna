-- =============================================================================
-- Datapipeline_CSJOBS_Malaysia
-- Target PostgreSQL 15+ / PostGIS schema
--
-- This file defines a clean schema for a NEW database.
-- It is not a migration script and must not be run against the existing
-- job_market database.
-- =============================================================================

BEGIN;

CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public;
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;

-- ---------------------------------------------------------------------------
-- 1. Reference and dimension tables
-- ---------------------------------------------------------------------------

CREATE TABLE public.companies (
    company_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    website_url TEXT,
    logo_url TEXT,
    registration_number VARCHAR(50),
    registration_country VARCHAR(2),
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT companies_registration_country_format_ck
        CHECK (
            registration_country IS NULL
            OR registration_country ~ '^[A-Z]{2}$'
        )
);

-- Company names are intentionally not unique: different legal entities may
-- share a trading name. Registration details can help distinguish them.

CREATE TABLE public.locations (
    location_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    city VARCHAR(100),
    district VARCHAR(100),
    locality VARCHAR(100),
    state VARCHAR(100),
    country VARCHAR(100),
    latitude NUMERIC,
    longitude NUMERIC,
    CONSTRAINT locations_geographic_coordinates_ck
        CHECK (
            (latitude IS NULL OR latitude BETWEEN -90 AND 90)
            AND
            (longitude IS NULL OR longitude BETWEEN -180 AND 180)
        ),
    CONSTRAINT locations_natural_key_uq
        UNIQUE NULLS NOT DISTINCT (city, district, locality, state, country)
);

CREATE TABLE public.job_roles (
    role_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE
);

CREATE TABLE public.role_catalog (
    role_id BIGINT PRIMARY KEY REFERENCES public.job_roles(role_id) ON DELETE CASCADE,
    priority INTEGER NOT NULL UNIQUE,
    is_tech BOOLEAN NOT NULL,
    includes TEXT[] NOT NULL CHECK (cardinality(includes) > 0),
    excludes TEXT[] NOT NULL DEFAULT '{}',
    contexts TEXT[] NOT NULL DEFAULT '{}'
);

CREATE TABLE public.skills (
    skill_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE
);

CREATE TABLE public.skill_aliases (
    skill_id BIGINT NOT NULL,
    alias VARCHAR(100) NOT NULL,
    match_type VARCHAR(30) NOT NULL DEFAULT 'whole_word',
    CONSTRAINT skill_aliases_pkey PRIMARY KEY (skill_id, alias),
    CONSTRAINT skill_aliases_skill_fk
        FOREIGN KEY (skill_id)
        REFERENCES public.skills(skill_id)
        ON DELETE CASCADE,
    CONSTRAINT skill_aliases_alias_not_empty_ck
        CHECK (BTRIM(alias) <> ''),
    CONSTRAINT skill_aliases_match_type_ck
        CHECK (
            match_type IN (
                'whole_word',
                'go_language',
                'network_context',
                'excel_context'
            )
        )
);

CREATE UNIQUE INDEX uq_skill_aliases_alias_lower
    ON public.skill_aliases (LOWER(alias));

CREATE TABLE public.benefits (
    benefit_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    category VARCHAR(50)
);

CREATE TABLE public.benefit_catalog (
    benefit_id BIGINT PRIMARY KEY REFERENCES public.benefits(benefit_id) ON DELETE CASCADE,
    keywords TEXT[] NOT NULL CHECK (cardinality(keywords) > 0)
);

CREATE TABLE public.benefit_headers (
    header TEXT PRIMARY KEY CHECK (BTRIM(header) <> '')
);

CREATE TABLE public.requirement_patterns (
    requirement_type VARCHAR(20) NOT NULL CHECK (requirement_type IN ('language', 'education')),
    requirement_value VARCHAR(100) NOT NULL,
    pattern TEXT NOT NULL CHECK (BTRIM(pattern) <> ''),
    priority INTEGER NOT NULL,
    is_generic BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (requirement_type, requirement_value, pattern),
    UNIQUE (requirement_type, priority)
);

-- ---------------------------------------------------------------------------
-- 2. Geographic reference and location-resolution tables
-- ---------------------------------------------------------------------------

CREATE TABLE public.malaysia_geo_reference (
    geo_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    type VARCHAR(50) NOT NULL,
    parent_name VARCHAR(255),
    state VARCHAR(100),
    country VARCHAR(100) DEFAULT 'Malaysia',
    latitude NUMERIC,
    longitude NUMERIC,
    aliases TEXT[],
    geometry public.geometry(MultiPolygon, 4326),
    CONSTRAINT malaysia_geo_reference_name_type_parent_uq
        UNIQUE (name, type, parent_name),
    CONSTRAINT malaysia_geo_reference_coordinates_ck
        CHECK (
            (latitude IS NULL OR latitude BETWEEN -90 AND 90)
            AND
            (longitude IS NULL OR longitude BETWEEN -180 AND 180)
        )
);

CREATE TABLE public.location_aliases (
    alias_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alias_name VARCHAR(255) NOT NULL UNIQUE,
    geo_id BIGINT NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT location_aliases_geo_fk
        FOREIGN KEY (geo_id)
        REFERENCES public.malaysia_geo_reference(geo_id)
        ON DELETE RESTRICT
);

CREATE TABLE public.location_mapping (
    mapping_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    raw_location VARCHAR(255) NOT NULL UNIQUE,
    city VARCHAR(100),
    state VARCHAR(100),
    country VARCHAR(100) DEFAULT 'Malaysia',
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    district VARCHAR(100),
    locality VARCHAR(100),
    geo_id BIGINT,
    CONSTRAINT location_mapping_geo_fk
        FOREIGN KEY (geo_id)
        REFERENCES public.malaysia_geo_reference(geo_id)
        ON DELETE RESTRICT
);

-- geo_id remains nullable in location_mapping so unresolved source locations
-- can be retained until the location resolver matches them.

-- ---------------------------------------------------------------------------
-- 3. Raw ingestion and normalized job tables
-- ---------------------------------------------------------------------------

CREATE TABLE public.headcount_sync_state (
    scope TEXT PRIMARY KEY,
    query TEXT NOT NULL,
    last_successful_until TIMESTAMP WITH TIME ZONE NOT NULL,
    changes_cursor TEXT,
    changes_query TEXT,
    changes_last_event_at TIMESTAMP WITH TIME ZONE
);

CREATE TABLE public.headcount_baseline_state (
    scope TEXT PRIMARY KEY,
    query TEXT NOT NULL,
    page_size INTEGER NOT NULL CHECK (page_size > 0),
    started_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    next_cursor TEXT,
    complete BOOLEAN NOT NULL DEFAULT FALSE,
    blocked_reason TEXT
);

CREATE TABLE public.headcount_baseline_pages (
    page_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scope TEXT NOT NULL REFERENCES public.headcount_baseline_state(scope),
    request_cursor TEXT,
    next_cursor TEXT,
    payload JSONB NOT NULL,
    review JSONB NOT NULL DEFAULT '[]'::jsonb,
    processed_at TIMESTAMP WITH TIME ZONE,
    UNIQUE NULLS NOT DISTINCT (scope, request_cursor)
);

CREATE TABLE public.raw_jobs (
    raw_job_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source VARCHAR(100) NOT NULL,
    external_job_id VARCHAR(255) NOT NULL,
    raw_data JSONB NOT NULL,
    scraped_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    processing_status VARCHAR(50) NOT NULL DEFAULT 'pending',
    processed_at TIMESTAMP WITHOUT TIME ZONE,
    error_message TEXT,
    CONSTRAINT raw_jobs_source_external_id_uq
        UNIQUE (source, external_job_id)
);

CREATE TABLE public.jobs (
    job_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    raw_job_id BIGINT NOT NULL UNIQUE,
    source VARCHAR(100) NOT NULL,
    external_job_id VARCHAR(255) NOT NULL,
    company_id BIGINT,
    location_id BIGINT,
    title VARCHAR(255) NOT NULL,
    url TEXT,
    description TEXT,
    employment_type VARCHAR(50),
    salary_min NUMERIC,
    salary_max NUMERIC,
    salary_currency VARCHAR(3),
    salary_period VARCHAR(20),
    work_arrangement VARCHAR(50),
    seniority_level VARCHAR(50),
    required_experience_years INTEGER,
    visa_sponsorship BOOLEAN,
    posted_at TIMESTAMP WITHOUT TIME ZONE,
    is_active BOOLEAN DEFAULT TRUE,
    expired_at TIMESTAMP WITHOUT TIME ZONE,
    metadata JSONB,
    search_vector tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', COALESCE(title, '')), 'A') ||
        setweight(to_tsvector('english', COALESCE(description, '')), 'B')
    ) STORED,
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT jobs_source_external_id_uq
        UNIQUE (source, external_job_id),

    CONSTRAINT jobs_raw_job_fk
        FOREIGN KEY (raw_job_id)
        REFERENCES public.raw_jobs(raw_job_id)
        ON DELETE RESTRICT,

    CONSTRAINT jobs_company_fk
        FOREIGN KEY (company_id)
        REFERENCES public.companies(company_id)
        ON DELETE NO ACTION,

    CONSTRAINT jobs_location_fk
        FOREIGN KEY (location_id)
        REFERENCES public.locations(location_id)
        ON DELETE NO ACTION,

    CONSTRAINT jobs_salary_range_ck
        CHECK (
            salary_min IS NULL
            OR salary_max IS NULL
            OR salary_min <= salary_max
        ),

    CONSTRAINT jobs_salary_currency_format_ck
        CHECK (
            salary_currency IS NULL
            OR salary_currency ~ '^[A-Z]{3}$'
        ),

    CONSTRAINT jobs_experience_years_ck
        CHECK (
            required_experience_years IS NULL
            OR required_experience_years >= 0
        ),

    CONSTRAINT jobs_expiry_after_posting_ck
        CHECK (
            expired_at IS NULL
            OR posted_at IS NULL
            OR expired_at >= posted_at
        )
);

-- raw_job_id is unique because one raw source record produces at most one
-- normalized job record in this pipeline.

-- ---------------------------------------------------------------------------
-- 4. Job-to-role, job-to-skill, job-requirement, and benefit relationships
-- ---------------------------------------------------------------------------

CREATE TABLE public.job_role_mapping (
    job_id BIGINT NOT NULL,
    role_id BIGINT NOT NULL,
    role_type VARCHAR(20) NOT NULL,
    confidence NUMERIC,
    CONSTRAINT job_role_mapping_pkey PRIMARY KEY (job_id, role_id),
    CONSTRAINT job_role_mapping_job_fk
        FOREIGN KEY (job_id)
        REFERENCES public.jobs(job_id)
        ON DELETE CASCADE,
    CONSTRAINT job_role_mapping_role_fk
        FOREIGN KEY (role_id)
        REFERENCES public.job_roles(role_id)
        ON DELETE RESTRICT,
    CONSTRAINT job_role_mapping_role_type_ck
        CHECK (role_type IN ('primary', 'secondary')),
    CONSTRAINT job_role_mapping_confidence_ck
        CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1)
);

-- At most one primary role per job. A job may have multiple secondary roles.
CREATE UNIQUE INDEX uq_job_role_primary
    ON public.job_role_mapping (job_id)
    WHERE role_type = 'primary';

CREATE TABLE public.job_skills (
    job_id BIGINT NOT NULL,
    skill_id BIGINT NOT NULL,
    skill_type VARCHAR(50),
    CONSTRAINT job_skills_pkey PRIMARY KEY (job_id, skill_id),
    CONSTRAINT job_skills_job_fk
        FOREIGN KEY (job_id)
        REFERENCES public.jobs(job_id)
        ON DELETE CASCADE,
    CONSTRAINT job_skills_skill_fk
        FOREIGN KEY (skill_id)
        REFERENCES public.skills(skill_id)
        ON DELETE CASCADE
);

CREATE TABLE public.job_requirements (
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

CREATE INDEX idx_job_requirements_lookup
    ON public.job_requirements
        (requirement_type, requirement_value, requirement_status);

CREATE TABLE public.job_benefits (
    job_id BIGINT NOT NULL,
    benefit_id BIGINT NOT NULL,
    CONSTRAINT job_benefits_pkey PRIMARY KEY (job_id, benefit_id),
    CONSTRAINT job_benefits_job_fk
        FOREIGN KEY (job_id)
        REFERENCES public.jobs(job_id)
        ON DELETE CASCADE,
    CONSTRAINT job_benefits_benefit_fk
        FOREIGN KEY (benefit_id)
        REFERENCES public.benefits(benefit_id)
        ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- 5. Analytics tables
-- ---------------------------------------------------------------------------

CREATE TABLE public.job_statistics (
    statistic_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    state VARCHAR(100),
    total_jobs INTEGER,
    average_salary NUMERIC,
    salary_currency VARCHAR(3),
    calculated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT job_statistics_total_jobs_ck
        CHECK (total_jobs IS NULL OR total_jobs >= 0),
    CONSTRAINT job_statistics_average_salary_ck
        CHECK (average_salary IS NULL OR average_salary >= 0),
    CONSTRAINT job_statistics_salary_currency_format_ck
        CHECK (
            salary_currency IS NULL
            OR salary_currency ~ '^[A-Z]{3}$'
        )
);

CREATE TABLE public.skill_trends (
    trend_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    skill_id BIGINT NOT NULL,
    month DATE NOT NULL,
    demand_count INTEGER NOT NULL,
    CONSTRAINT skill_trends_skill_month_uq UNIQUE (skill_id, month),
    CONSTRAINT skill_trends_skill_fk
        FOREIGN KEY (skill_id)
        REFERENCES public.skills(skill_id)
        ON DELETE RESTRICT,
    CONSTRAINT skill_trends_demand_count_ck
        CHECK (demand_count >= 0)
);

CREATE TABLE public.state_job_summary (
    state VARCHAR(100) PRIMARY KEY,
    total_jobs INTEGER NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT state_job_summary_total_jobs_ck
        CHECK (total_jobs >= 0)
);

-- ---------------------------------------------------------------------------
-- 6. Supporting indexes
-- ---------------------------------------------------------------------------

-- Jobs: retain useful existing access paths.
CREATE INDEX idx_jobs_active
    ON public.jobs (is_active);

CREATE INDEX idx_jobs_company
    ON public.jobs (company_id);

CREATE INDEX idx_jobs_location
    ON public.jobs (location_id);

CREATE INDEX idx_jobs_source_posted_at
    ON public.jobs (source, posted_at DESC);

CREATE INDEX idx_jobs_posted_at_desc
    ON public.jobs (posted_at DESC NULLS LAST, job_id DESC);

CREATE INDEX idx_jobs_search_vector
    ON public.jobs
    USING GIN (search_vector);

CREATE INDEX idx_jobs_title_trgm
    ON public.jobs
    USING GIN (title gin_trgm_ops);

CREATE INDEX idx_companies_name_trgm
    ON public.companies
    USING GIN (name gin_trgm_ops);

-- Raw ingestion: status index plus a smaller index for pending work.
CREATE INDEX idx_raw_jobs_status
    ON public.raw_jobs (processing_status);

CREATE INDEX idx_raw_jobs_pending
    ON public.raw_jobs (scraped_at)
    WHERE processing_status = 'pending';

-- Reverse lookups on relationship tables.
CREATE INDEX idx_job_role_mapping_role
    ON public.job_role_mapping (role_id);

CREATE INDEX idx_job_skills_skill
    ON public.job_skills (skill_id);

CREATE INDEX idx_job_benefits_benefit
    ON public.job_benefits (benefit_id);

-- Geographic foreign-key lookups and spatial queries.
CREATE INDEX idx_location_aliases_geo
    ON public.location_aliases (geo_id);

CREATE INDEX idx_location_mapping_geo
    ON public.location_mapping (geo_id);

CREATE INDEX malaysia_geo_reference_geometry_idx
    ON public.malaysia_geo_reference
    USING GIST (geometry);

COMMIT;

-- End of target schema.
