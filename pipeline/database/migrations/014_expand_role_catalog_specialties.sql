BEGIN;

-- Move catch-all roles after new specialty roles without colliding on UNIQUE(priority).
UPDATE public.role_catalog AS catalog
SET priority = 1028
FROM public.job_roles AS roles
WHERE catalog.role_id = roles.role_id
  AND roles.name = 'Software Engineer'
  AND catalog.priority = 25;

UPDATE public.role_catalog AS catalog
SET priority = 1029
FROM public.job_roles AS roles
WHERE catalog.role_id = roles.role_id
  AND roles.name = 'IT Support'
  AND catalog.priority = 26;

UPDATE public.role_catalog AS catalog
SET priority = 28
FROM public.job_roles AS roles
WHERE catalog.role_id = roles.role_id
  AND roles.name = 'Software Engineer'
  AND catalog.priority = 1028;

UPDATE public.role_catalog AS catalog
SET priority = 29
FROM public.job_roles AS roles
WHERE catalog.role_id = roles.role_id
  AND roles.name = 'IT Support'
  AND catalog.priority = 1029;

-- Add specialty roles.
INSERT INTO public.job_roles (name)
VALUES
    ('Full Stack Developer'),
    ('Mobile Developer'),
    ('Embedded Software Engineer')
ON CONFLICT (name) DO NOTHING;

INSERT INTO public.role_catalog (role_id, priority, includes, excludes, contexts, is_tech)
SELECT
    roles.role_id,
    seed.priority,
    seed.includes,
    ARRAY[]::text[],
    ARRAY[]::text[],
    TRUE
FROM (
    VALUES
        (
            'Full Stack Developer',
            25,
            ARRAY[
                'full stack developer',
                'full-stack developer',
                'fullstack developer',
                'full stack software engineer',
                'full-stack software engineer',
                'fullstack software engineer',
                'full stack engineer',
                'full-stack engineer',
                'fullstack engineer',
                'full stack',
                'full-stack',
                'fullstack'
            ]
        ),
        (
            'Mobile Developer',
            26,
            ARRAY[
                'android developer',
                'ios developer',
                'mobile app developer',
                'mobile developer',
                'android software engineer',
                'ios software engineer',
                'mobile software engineer',
                'software engineer, mobile',
                'app developer'
            ]
        ),
        (
            'Embedded Software Engineer',
            27,
            ARRAY[
                'embedded software engineer',
                'embedded engineer',
                'firmware engineer'
            ]
        )
) AS seed(role_name, priority, includes)
JOIN public.job_roles AS roles ON roles.name = seed.role_name
ON CONFLICT (role_id) DO NOTHING;

-- Expand Cybersecurity and Backend Developer aliases.
WITH role_alias_seed(role_name, alias) AS (
    VALUES
        ('Cybersecurity', 'security software engineer'),
        ('Cybersecurity', 'devsecops'),
        ('Backend Developer', 'backend software engineer'),
        ('Backend Developer', 'back-end software engineer'),
        ('Backend Developer', 'back end software engineer'),
        ('Backend Developer', 'software engineer, backend'),
        ('Backend Developer', 'software engineer (back-end)'),
        ('Backend Developer', 'software engineer (backend)'),
        ('Backend Developer', 'backend engineer'),
        ('Backend Developer', 'back-end engineer')
),
catalog_updates AS (
    SELECT
        roles.role_id,
        ARRAY_AGG(DISTINCT alias ORDER BY alias) AS aliases
    FROM role_alias_seed AS seed
    JOIN public.job_roles AS roles ON roles.name = seed.role_name
    GROUP BY roles.role_id
)
UPDATE public.role_catalog AS catalog
SET includes = ARRAY(
    SELECT DISTINCT keyword
    FROM unnest(catalog.includes || updates.aliases) AS keyword
)
FROM catalog_updates AS updates
WHERE catalog.role_id = updates.role_id;

COMMIT;
