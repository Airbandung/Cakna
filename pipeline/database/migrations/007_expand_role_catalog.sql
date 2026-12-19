BEGIN;

WITH role_alias_seed(role_name, alias) AS (
    VALUES
        ('DevOps Engineer', 'cloud & it infra engineer'),
        ('System Engineer', 'it infrastructure engineer'),
        ('System Engineer', 'infrastructure engineer'),
        ('IT Operations', 'trainer for it'),
        ('IT Operations', 'executive, it'),
        ('Software Engineer', 'software engineering manager'),
        ('Software Engineer', 'java engineer')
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
