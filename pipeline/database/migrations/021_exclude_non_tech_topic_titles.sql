BEGIN;

-- Topic words such as "cybersecurity" also appear in marketing, teaching and
-- sales titles, which are not tech jobs.
WITH additions(role_name, excludes) AS (
    VALUES
        ('Cybersecurity', ARRAY[
            'marketing', 'professor', 'lecturer', 'sales manager',
            'sales executive', 'account manager'
        ]),
        ('Software Engineer', ARRAY['sales cum'])
)
UPDATE public.role_catalog AS catalog
SET excludes = ARRAY(
        SELECT DISTINCT keyword
        FROM unnest(catalog.excludes || additions.excludes) AS keyword
    )
FROM additions
JOIN public.job_roles AS roles ON roles.name = additions.role_name
WHERE catalog.role_id = roles.role_id;

COMMIT;
