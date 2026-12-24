\set ON_ERROR_STOP on

BEGIN READ ONLY;

DO $verify$
DECLARE
    role_name text;
BEGIN
    -- Verify the target database.
    IF current_database() <> 'portfolio_dev' THEN
        RAISE EXCEPTION
            'Expected portfolio_dev, got %',
            current_database();
    END IF;

    -- Verify common role requirements.
    FOREACH role_name IN ARRAY ARRAY[
        'portfolio_app',
        'portfolio_migrator'
    ]
    LOOP
        -- Verify role existence.
        IF NOT EXISTS (
            SELECT 1
            FROM pg_roles
            WHERE rolname = role_name
        ) THEN
            RAISE EXCEPTION
                'Missing role: %',
                role_name;
        END IF;

        -- Verify role attributes.
        IF EXISTS (
            SELECT 1
            FROM pg_roles
            WHERE rolname = role_name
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
                'Unexpected role attributes: %',
                role_name;
        END IF;

        -- Verify database connection permission.
        IF NOT has_database_privilege(
            role_name,
            current_database(),
            'CONNECT'
        ) THEN
            RAISE EXCEPTION
                '% lacks CONNECT',
                role_name;
        END IF;

        -- Verify schema access.
        IF NOT has_schema_privilege(
            role_name,
            'public',
            'USAGE'
        ) THEN
            RAISE EXCEPTION
                '% lacks USAGE on public',
                role_name;
        END IF;
    END LOOP;

    -- Keep migration privileges separate from the API.
    IF pg_has_role(
        'portfolio_app',
        'portfolio_migrator',
        'MEMBER'
    ) THEN
        RAISE EXCEPTION
            'portfolio_app is a member of portfolio_migrator';
    END IF;

    RAISE NOTICE 'Migration role membership check passed';

    -- The application must not create schema objects.
    IF has_schema_privilege(
        'portfolio_app',
        'public',
        'CREATE'
    ) THEN
        RAISE EXCEPTION
            'portfolio_app can create objects in public';
    END IF;

    -- The migrator must be able to create schema objects.
    IF NOT has_schema_privilege(
        'portfolio_migrator',
        'public',
        'CREATE'
    ) THEN
        RAISE EXCEPTION
            'portfolio_migrator lacks CREATE on public';
    END IF;
END;
$verify$;

-- Verify table existence, ownership and permissions.
DO $tables$
DECLARE
    item record;
    action text;
    expected boolean;
    actual boolean;
BEGIN
    FOR item IN
        SELECT
            p.name,
            p.allowed,
            t.tablename AS actual_name,
            t.tableowner
        FROM (
            VALUES
                (
                    'users',
                    ARRAY['SELECT', 'INSERT']
                ),
                (
                    'projects',
                    ARRAY['SELECT', 'INSERT', 'DELETE']
                ),
                (
                    'images',
                    ARRAY['SELECT', 'INSERT', 'DELETE']
                ),
                (
                    'refresh_tokens',
                    ARRAY['SELECT', 'INSERT']
                ),
                (
                    'pending_image_deletions',
                    ARRAY['SELECT', 'INSERT', 'DELETE']
                ),
                (
                    'alembic_version',
                    ARRAY[]::text[]
                )
        ) AS p(name, allowed)

        FULL JOIN (
            SELECT
                tablename,
                tableowner
            FROM pg_tables
            WHERE schemaname = 'public'
        ) AS t
            ON t.tablename = p.name
    LOOP
        -- Reject tables missing from the permission policy.
        IF item.name IS NULL THEN
            RAISE EXCEPTION
                'Unexpected table: public.%',
                item.actual_name;
        END IF;

        -- Verify table existence.
        IF item.tableowner IS NULL THEN
            RAISE EXCEPTION
                'Missing table: public.%',
                item.name;
        END IF;

        -- Verify table ownership.
        IF item.tableowner <> 'portfolio_migrator' THEN
            RAISE EXCEPTION
                'Unexpected owner of public.%: %',
                item.name,
                item.tableowner;
        END IF;

        -- Verify table-level permissions.
        FOREACH action IN ARRAY ARRAY[
            'SELECT',
            'INSERT',
            'UPDATE',
            'DELETE',
            'TRUNCATE',
            'REFERENCES',
            'TRIGGER'
        ]
        LOOP
            expected := action = ANY(item.allowed);

            actual := has_table_privilege(
                'portfolio_app',
                format('public.%I', item.name),
                action
            );

            IF actual IS DISTINCT FROM expected THEN
                RAISE EXCEPTION
                    'public.%: % expected %, got %',
                    item.name,
                    action,
                    expected,
                    actual;
            END IF;
        END LOOP;
    END LOOP;
END;
$tables$;

-- Verify column-level permissions.
DO $columns$
DECLARE
    policy record;
    col text;
    target text;
BEGIN
    FOR policy IN
        SELECT *
        FROM (
            VALUES
                (
                    'users',
                    ARRAY['updated_at']
                ),
                (
                    'projects',
                    ARRAY[
                        'title',
                        'description',
                        'github_url',
                        'demo_url',
                        'is_published',
                        'updated_at'
                    ]
                ),
                (
                    'refresh_tokens',
                    ARRAY[
                        'status',
                        'used_at',
                        'revoked_at',
                        'updated_at'
                    ]
                ),
                (
                    'images',
                    ARRAY[]::text[]
                ),
                (
                    'pending_image_deletions',
                    ARRAY[]::text[]
                ),
                (
                    'alembic_version',
                    ARRAY[]::text[]
                )
        ) AS p(tbl, writable)
    LOOP
        target := format('public.%I', policy.tbl);

        -- Verify required UPDATE permissions.
        FOREACH col IN ARRAY policy.writable
        LOOP
            IF has_column_privilege(
                'portfolio_app',
                target,
                col,
                'UPDATE'
            ) IS NOT TRUE THEN
                RAISE EXCEPTION
                    'Missing UPDATE on %.%',
                    target,
                    col;
            END IF;
        END LOOP;

        -- Reject unexpected UPDATE permissions.
        FOR col IN
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = policy.tbl
        LOOP
            IF NOT (col = ANY(policy.writable))
               AND has_column_privilege(
                   'portfolio_app',
                   target,
                   col,
                   'UPDATE'
               )
            THEN
                RAISE EXCEPTION
                    'Unexpected UPDATE on %.%',
                    target,
                    col;
            END IF;
        END LOOP;

        -- Reject REFERENCES permissions on any column.
        IF has_any_column_privilege(
            'portfolio_app',
            target,
            'REFERENCES'
        ) THEN
            RAISE EXCEPTION
                'Unexpected REFERENCES on %',
                target;
        END IF;
    END LOOP;

    -- Protect Alembic metadata.
    IF has_any_column_privilege(
        'portfolio_app',
        'public.alembic_version',
        'SELECT, INSERT'
    ) THEN
        RAISE EXCEPTION
            'Unexpected column access on public.alembic_version';
    END IF;
END;
$columns$;

-- Verify sequence existence, ownership and permissions.
DO $sequences$
DECLARE
    tbl text;
    seq text;
    owner_name text;
    linked_seq text;

    id_tables CONSTANT text[] := ARRAY[
        'users',
        'projects',
        'images',
        'refresh_tokens'
    ];
BEGIN
    -- Reject sequences outside the expected policy.
    FOR seq IN
        SELECT sequencename::text
        FROM pg_sequences
        WHERE schemaname = 'public'

        EXCEPT

        SELECT name || '_id_seq'
        FROM unnest(id_tables) AS t(name)
    LOOP
        RAISE EXCEPTION
            'Unexpected sequence: public.%',
            seq;
    END LOOP;

    FOREACH tbl IN ARRAY id_tables
    LOOP

        -- Build the expected sequence name.
        seq := format(
            'public.%I',
            tbl || '_id_seq'
        );

        -- Read the sequence owner.
        SELECT sequenceowner
        INTO owner_name
        FROM pg_sequences
        WHERE schemaname = 'public'
          AND sequencename = (tbl || '_id_seq');

        -- Verify sequence existence.
        IF NOT FOUND THEN
            RAISE EXCEPTION
                'Missing sequence: %',
                seq;
        END IF;

        -- Verify sequence ownership.
        IF owner_name IS DISTINCT FROM 'portfolio_migrator' THEN
            RAISE EXCEPTION
                'Unexpected owner of %: %',
                seq,
                owner_name;
        END IF;

        -- Verify the sequence associated with the id column.
        linked_seq := pg_get_serial_sequence(
            format('public.%I', tbl),
            'id'
        );

        IF linked_seq IS DISTINCT FROM seq THEN
            RAISE EXCEPTION
                'public.%.id: expected %, got %',
                tbl,
                seq,
                linked_seq;
        END IF;

        -- Require USAGE for generated IDs.
        IF has_sequence_privilege(
            'portfolio_app',
            seq,
            'USAGE'
        ) IS NOT TRUE THEN
            RAISE EXCEPTION
                'Missing USAGE on %',
                seq;
        END IF;

        -- Reject unnecessary SELECT permission.
        IF has_sequence_privilege(
            'portfolio_app',
            seq,
            'SELECT'
        ) THEN
            RAISE EXCEPTION
                'Unexpected SELECT on %',
                seq;
        END IF;

        -- Reject permission to reset sequence values.
        IF has_sequence_privilege(
            'portfolio_app',
            seq,
            'UPDATE'
        ) THEN
            RAISE EXCEPTION
                'Unexpected UPDATE on %',
                seq;
        END IF;
    END LOOP;
END;
$sequences$;

-- Verify that application privileges cannot be delegated.
DO $delegation$
DECLARE
    app CONSTANT text := 'portfolio_app';
    target text;
    action text;
BEGIN
    -- Database privileges.
    IF has_database_privilege(
        app,
        current_database(),
        'CONNECT WITH GRANT OPTION'
    ) THEN
        RAISE EXCEPTION
            'API can delegate CONNECT';
    END IF;

    -- Schema privileges.
    IF has_schema_privilege(
        app,
        'public',
        'USAGE WITH GRANT OPTION'
    ) THEN
        RAISE EXCEPTION
            'API can delegate USAGE on public';
    END IF;

    -- Table and column privileges.
    FOR target IN
        SELECT format('public.%I', tablename)
        FROM pg_tables
        WHERE schemaname = 'public'
    LOOP
        FOREACH action IN ARRAY ARRAY[
            'SELECT',
            'INSERT',
            'UPDATE',
            'REFERENCES'
        ]
        LOOP
            IF has_any_column_privilege(
                app,
                target,
                action || ' WITH GRANT OPTION'
            ) THEN
                RAISE EXCEPTION
                    'API can delegate % on % or its columns',
                    action,
                    target;
            END IF;
        END LOOP;

        FOREACH action IN ARRAY ARRAY[
            'DELETE',
            'TRUNCATE',
            'TRIGGER'
        ]
        LOOP
            IF has_table_privilege(
                app,
                target,
                action || ' WITH GRANT OPTION'
            ) THEN
                RAISE EXCEPTION
                    'API can delegate % on %',
                    action,
                    target;
            END IF;
        END LOOP;
    END LOOP;

    -- Sequence privileges.
    FOR target IN
        SELECT format('public.%I', sequencename)
        FROM pg_sequences
        WHERE schemaname = 'public'
    LOOP
        IF has_sequence_privilege(
            app,
            target,
            'USAGE WITH GRANT OPTION'
        ) THEN
            RAISE EXCEPTION
                'API can delegate USAGE on %',
                target;
        END IF;
    END LOOP;

    -- Role administration privileges.
    FOR target IN
        SELECT rolname
        FROM pg_roles
    LOOP
        IF pg_has_role(
            app,
            target,
            'MEMBER WITH ADMIN OPTION'
        ) THEN
            RAISE EXCEPTION
                'API can manage membership in %',
                target;
        END IF;
    END LOOP;
END;
$delegation$;

COMMIT;

\echo Role, schema, table, column, sequence and delegation checks passed
