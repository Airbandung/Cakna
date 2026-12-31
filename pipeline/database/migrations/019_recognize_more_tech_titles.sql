BEGIN;

-- Recognize tech titles found by the wider Headcount search. "developer" is a
-- catch-all on Software Engineer, so specialty roles still match first.
WITH additions(role_name, includes, excludes) AS (
    VALUES
        ('Cybersecurity', ARRAY[
            'cyber security', 'security operations engineer',
            'security operation engineer', 'endpoint security',
            'cyber threat intelligence'
        ], ARRAY[]::text[]),
        ('DevOps Engineer', ARRAY[
            'cloud platform engineer', 'cloud support engineer',
            'cloud operations engineer', 'cloud operation engineer',
            'cloud delivery engineer', 'cloud managed services engineer'
        ], ARRAY[]::text[]),
        ('Data Engineer', ARRAY[
            'data platform engineer', 'data warehouse engineer',
            'data integration engineer', 'data warehouse developer',
            'hadoop developer'
        ], ARRAY[]::text[]),
        ('Data Scientist', ARRAY[
            'data science', 'artificial intelligence engineer', 'ai developer',
            'ai platform engineer', 'ai solutions engineer',
            'ai automation engineer', 'ai research engineer',
            'ai integrations engineer', 'ai model optimization engineer'
        ], ARRAY['lecturer', 'professor']),
        ('Network Engineer', ARRAY[
            'network support engineer', 'network operations engineer',
            'network operation engineer', 'network build engineer',
            'engineer - network'
        ], ARRAY[]::text[]),
        ('Backend Developer', ARRAY[
            'backend development engineer'
        ], ARRAY[]::text[]),
        ('Frontend Developer', ARRAY[
            'frontend engineer', 'front end engineer', 'front-end engineer',
            'frontend development engineer', 'angular developer', 'ui developer'
        ], ARRAY[]::text[]),
        ('QA Engineer', ARRAY[
            'qa automation engineer', 'software quality engineer', 'software qa'
        ], ARRAY[]::text[]),
        ('Data Analyst', ARRAY[
            'power bi developer', 'qliksense developer', 'data science analyst'
        ], ARRAY[]::text[]),
        ('Technical Product Owner', ARRAY[
            'software product owner'
        ], ARRAY[]::text[]),
        ('Mobile Developer', ARRAY[
            'mobile engineer', 'mobile apps developer', 'android native developer',
            'ios native developer', 'react native developer', 'flutter developer'
        ], ARRAY[]::text[]),
        ('Software Engineer', ARRAY[
            'developer', 'software engineering', 'software development',
            'engineer, software', 'engineer - software', 'platform engineer',
            'software reliability engineer', 'software intern',
            'software internship', 'software graduate internship'
        ], ARRAY[
            'property developer', 'business developer', 'product developer',
            'area developer', 'educational developer', 'proposal developer',
            'developer education', 'developer management', 'account manager',
            'project planning', 'talent acquisition', 'lecturer', 'professor',
            'housing developer', 'developer industry', 'sales executive',
            'accounts executive', 'site supervisor', 'general manager',
            'marketing (developer)'
        ])
)
UPDATE public.role_catalog AS catalog
SET includes = ARRAY(
        SELECT DISTINCT keyword
        FROM unnest(catalog.includes || additions.includes) AS keyword
    ),
    excludes = ARRAY(
        SELECT DISTINCT keyword
        FROM unnest(catalog.excludes || additions.excludes) AS keyword
    )
FROM additions
JOIN public.job_roles AS roles ON roles.name = additions.role_name
WHERE catalog.role_id = roles.role_id;

COMMIT;
