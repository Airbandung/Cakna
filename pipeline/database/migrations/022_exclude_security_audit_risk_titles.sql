BEGIN;

-- Security audit and risk management jobs are governance work, not tech roles.
UPDATE public.role_catalog AS catalog
SET excludes = ARRAY(
        SELECT DISTINCT keyword
        FROM unnest(
            catalog.excludes
            || ARRAY['cybersecurity audit', 'cybersecurity risk management']
        ) AS keyword
    )
FROM public.job_roles AS roles
WHERE catalog.role_id = roles.role_id
  AND roles.name = 'Cybersecurity';

COMMIT;
