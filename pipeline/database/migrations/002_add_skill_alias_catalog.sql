BEGIN;

CREATE TABLE IF NOT EXISTS public.skill_aliases (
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
        CHECK (match_type IN ('whole_word', 'go_language'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_skill_aliases_alias_lower
    ON public.skill_aliases (LOWER(alias));

CREATE TEMP TABLE skill_alias_catalog_seed (
    skill_name VARCHAR(100) NOT NULL,
    alias VARCHAR(100) NOT NULL,
    match_type VARCHAR(30) NOT NULL
) ON COMMIT DROP;

INSERT INTO skill_alias_catalog_seed(skill_name, alias, match_type)
VALUES
    ('Python', 'python', 'whole_word'),
    ('Java', 'java', 'whole_word'),
    ('JavaScript', 'javascript', 'whole_word'),
    ('TypeScript', 'typescript', 'whole_word'),
    ('Scala', 'scala', 'whole_word'),
    ('Go', 'golang', 'whole_word'),
    ('Go', 'go', 'go_language'),
    ('Rust', 'rust', 'whole_word'),
    ('SQL', 'sql', 'whole_word'),
    ('MySQL', 'mysql', 'whole_word'),
    ('PostgreSQL', 'postgresql', 'whole_word'),
    ('PostgreSQL', 'postgres', 'whole_word'),
    ('MongoDB', 'mongodb', 'whole_word'),
    ('Oracle', 'oracle', 'whole_word'),
    ('ETL', 'etl', 'whole_word'),
    ('ELT', 'elt', 'whole_word'),
    ('Data Pipeline', 'data pipeline', 'whole_word'),
    ('Data Warehouse', 'data warehouse', 'whole_word'),
    ('Data Lake', 'data lake', 'whole_word'),
    ('Apache Spark', 'spark', 'whole_word'),
    ('Hadoop', 'hadoop', 'whole_word'),
    ('Kafka', 'kafka', 'whole_word'),
    ('Apache Airflow', 'airflow', 'whole_word'),
    ('dbt', 'dbt', 'whole_word'),
    ('AWS', 'aws', 'whole_word'),
    ('Azure', 'azure', 'whole_word'),
    ('Google Cloud', 'gcp', 'whole_word'),
    ('Docker', 'docker', 'whole_word'),
    ('Kubernetes', 'kubernetes', 'whole_word'),
    ('Terraform', 'terraform', 'whole_word'),
    ('Pandas', 'pandas', 'whole_word'),
    ('NumPy', 'numpy', 'whole_word'),
    ('Excel', 'excel', 'whole_word'),
    ('Tableau', 'tableau', 'whole_word'),
    ('Power BI', 'power bi', 'whole_word'),
    ('TensorFlow', 'tensorflow', 'whole_word'),
    ('PyTorch', 'pytorch', 'whole_word'),
    ('Scikit-Learn', 'scikit-learn', 'whole_word'),
    ('MATLAB', 'matlab', 'whole_word');

INSERT INTO public.skills(name)
SELECT DISTINCT skill_name
FROM skill_alias_catalog_seed
ON CONFLICT (name) DO NOTHING;

INSERT INTO public.skill_aliases(skill_id, alias, match_type)
SELECT s.skill_id, seed.alias, seed.match_type
FROM skill_alias_catalog_seed seed
JOIN public.skills s ON s.name = seed.skill_name
ON CONFLICT (skill_id, alias) DO UPDATE
SET match_type = EXCLUDED.match_type;

COMMIT;
