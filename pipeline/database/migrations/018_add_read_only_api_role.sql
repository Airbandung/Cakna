BEGIN;

-- Read-only role for the API. It has no password here, so it cannot log in
-- remotely until one is set with ALTER ROLE; see README.md.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cakna_api') THEN
        CREATE ROLE cakna_api LOGIN;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO cakna_api;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO cakna_api;

-- Covers tables and views this role creates later, such as a rebuilt mv_tech_jobs.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO cakna_api;

COMMIT;
