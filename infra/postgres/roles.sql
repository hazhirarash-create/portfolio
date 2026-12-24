\set ON_ERROR_STOP on

BEGIN;

DO $roles$
BEGIN
    -- Ensure the script targets the development database.
    IF current_database() <> 'portfolio_dev' THEN
        RAISE EXCEPTION
            'Expected portfolio_dev, got %',
            current_database();
    END IF;

    -- Create the migration role when missing.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'portfolio_migrator'
    ) THEN
        CREATE ROLE portfolio_migrator
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE;
    END IF;

    -- Create the application role when missing.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'portfolio_app'
    ) THEN
        CREATE ROLE portfolio_app
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE;
    END IF;

    -- Reject unexpected role attributes.
    IF EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname IN (
            'portfolio_migrator',
            'portfolio_app'
        )
        AND (
            NOT rolcanlogin
            OR rolsuper
            OR rolcreatedb
            OR rolcreaterole
            OR rolreplication
            OR rolbypassrls
        )
    ) THEN
        RAISE EXCEPTION
            'Unexpected portfolio role attributes';
    END IF;
END;
$roles$;

-- Database connection permissions.
GRANT CONNECT
ON DATABASE portfolio_dev
TO portfolio_migrator, portfolio_app;

-- Schema permissions.
GRANT USAGE, CREATE
ON SCHEMA public
TO portfolio_migrator;

GRANT USAGE
ON SCHEMA public
TO portfolio_app;

REVOKE CREATE
ON SCHEMA public
FROM portfolio_app;

-- Verify effective application permissions.
DO $check$
BEGIN
    IF has_schema_privilege(
        'portfolio_app',
        'public',
        'CREATE'
    ) THEN
        RAISE EXCEPTION
            'portfolio_app still has CREATE on public';
    END IF;
END;
$check$;

COMMIT;
