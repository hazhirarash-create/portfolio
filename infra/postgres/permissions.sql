\set ON_ERROR_STOP on

BEGIN;

SET LOCAL ROLE portfolio_migrator;

-- Users
GRANT
    SELECT,
    INSERT,
    UPDATE (updated_at)
ON TABLE public.users
TO portfolio_app;

-- Refresh tokens
GRANT
    SELECT,
    INSERT,
    UPDATE (
        status,
        used_at,
        revoked_at,
        updated_at
    )
ON TABLE public.refresh_tokens
TO portfolio_app;

-- Projects
GRANT
    SELECT,
    INSERT,
    DELETE,
    UPDATE (
        title,
        description,
        github_url,
        demo_url,
        is_published,
        updated_at
    )
ON TABLE public.projects
TO portfolio_app;

-- Images and pending deletions
GRANT
    SELECT,
    INSERT,
    DELETE
ON TABLE
    public.images,
    public.pending_image_deletions
TO portfolio_app;

-- Sequences used for generated primary keys
GRANT USAGE
ON SEQUENCE
    public.users_id_seq,
    public.projects_id_seq,
    public.images_id_seq,
    public.refresh_tokens_id_seq
TO portfolio_app;

COMMIT;
