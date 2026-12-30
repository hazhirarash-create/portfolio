# FastAPI Portfolio

A backend for a developer portfolio. Visitors can browse published projects and their images. Administrators can manage projects and upload or delete images. The project demonstrates REST API design, authentication, relational data modeling, transaction handling, and integration with PostgreSQL, Redis, and S3-compatible storage.

## Current status

The core API and the project image lifecycle are implemented. The upload, deletion, and cleanup paths have been exercised against a local Garage instance. PostgreSQL integration tests cover refresh-token transactions and both lock orderings between project deletion and image upload. The frontend and production deployment are upcoming milestones.

## Features

- **Projects** use published and draft states. Public lists have pagination and deterministic ordering by creation time and ID. The list loads related images with `selectinload`, and query-count tests cover the N+1 behavior.
- **Authentication** includes registration, password hashing, a common-password policy, and a breached-password lookup. Login issues access and refresh JWTs. Refresh tokens rotate, and reuse revokes the active tokens in the same family. Logout revokes the session's refresh-token family.
- **Authorization** separates public reads from administrative writes. Protected routes use Bearer authentication.
- **Login rate limiting** uses a Redis sorted set and an atomic Lua script. The default is five attempts per IP per 60 seconds. Rejected requests return `429` with `Retry-After`. The current policy allows login to proceed when Redis reports an error.
- **Project images** accept JPEG and PNG up to 5 MiB and 20 million pixels. Pillow validates the file contents. Garage stores the bytes, and the database records the project, storage key, content type, size, and response URL. Admins can add images to drafts. Public image reads require a published project.
- **Image cleanup** uses a durable database queue. Deleting an image or its project removes the affected database records and enqueues the associated Garage keys in the same transaction. A CLI command processes the pending jobs and leaves failed jobs available for retry.

SQLite is the default development database, with foreign keys enabled by the application. PostgreSQL is supported through Psycopg. Alembic manages the schema. Project and image records use hard deletion.

## Local development

The backend supports two local execution workflows:

- A Python virtual environment for development and testing.
- A Docker image for running the API, applying Alembic migrations,
  and processing pending image deletions.

The root [Compose configuration](compose.yaml) defines the API and
PostgreSQL 16 services. PostgreSQL uses a named volume and a readiness
health check. The API currently uses SQLite while the PostgreSQL
application integration is being completed.

Image operations require a separately running Garage instance.
Redis and Garage integration with the root Compose configuration
are planned.

### 1. Install the Python dependencies

Use Python 3.12 for local development.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pip check
```

`requirements.txt` lists the application dependencies. `requirements-dev.txt`
includes them and adds the dependencies needed to run the tests.

### 2. Configure the application

On first setup, copy `.env.example` to `.env` if you do not already have one.
The example contains local defaults. Generate a signing secret before starting
the API.

| Setting | Purpose and local default |
| --- | --- |
| `SECRET_KEY` | Required JWT signing secret. |
| `ALGORITHM` | JWT signing algorithm. Defaults to `HS256`. |
| `ACCESS_TOKEN_EXPIRE_MINUTES`, `REFRESH_TOKEN_EXPIRE_DAYS` | Access and refresh token lifetimes. Default to 30 minutes and 7 days. |
| `DATABASE_URL` | Complete SQLAlchemy connection URL for the application and Alembic. Mutually exclusive with the PostgreSQL component settings. |
| `DB_HOST` | PostgreSQL server hostname or IP address. |
| `DB_PORT` | PostgreSQL server port, from `1` to `65535`. |
| `DB_NAME` | PostgreSQL database name. |
| `DB_USER` | PostgreSQL login role for the current process. |
| `DB_PASSWORD` | Password for the configured PostgreSQL role. |
| `POSTGRES_PASSWORD` | Administrative PostgreSQL initialization password required by the local Compose database service. |
| `PG_TEST_DATABASE_URL` | Connection URL for the dedicated PostgreSQL integration test database. |
| `PYTHON_DOTENV_DISABLED` | Set to `1` to prevent the Python application from loading values from `.env`. |
| `REDIS_HOST`, `REDIS_PORT` | Login rate limiter endpoint. Default to `localhost:6379`. |
| `REDIS_CONNECT_TIMEOUT`, `REDIS_SOCKET_TIMEOUT` | Connection and socket operation timeouts in seconds. Both must be finite numbers greater than zero and default to `1`. |
| `CORS_ALLOWED_ORIGINS` | Comma-separated frontend origins, such as `http://localhost:3000`. Use scheme, host, and port without a path or trailing slash. The default is an empty allowlist. |
| `S3_ENDPOINT_URL`, `S3_REGION`, `S3_BUCKET_NAME` | Garage endpoint, signing region, and application bucket. Default to `http://127.0.0.1:3900`, `garage`, and `portfolio-images`. |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Garage access key pair read by Boto3. Export them in the shell that runs the API, CLI, or integration test. |

For a local development session, generate a signing secret and apply migrations before starting the API.

```bash
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
python -m alembic upgrade head
python -m uvicorn main:app --reload
```

With Uvicorn running, make a request from a second terminal.

```bash
curl -i http://127.0.0.1:8000/projects
```

A fresh database returns `200 OK` with an empty project list. Open [Swagger UI](http://127.0.0.1:8000/docs) to explore the API. The generated signing secret lasts for that shell session. Use a stable secret for an environment where issued tokens need to remain valid across restarts.

### Database configuration

The application and Alembic share the same database configuration
resolver in [`core/database_config.py`](core/database_config.py).

The project supports two mutually exclusive configuration methods.

#### Option A: Complete connection URL

```dotenv
DATABASE_URL=sqlite:///portfolio.db
```

For PostgreSQL, use an explicit Psycopg 3 connection URL.

```dotenv
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/DATABASE
```

Percent-encode special characters in credentials when supplying
a complete connection URL. Replace all placeholders with values
appropriate to your environment.

#### Option B: PostgreSQL component settings

```dotenv
DB_HOST=127.0.0.1
DB_PORT=5432
DB_NAME=portfolio_dev
DB_USER=portfolio_app
DB_PASSWORD=<your-local-password>
```

All five settings are required. Supply the original password value
when using component settings. SQLAlchemy constructs the connection
URL programmatically.

Use the database hostname appropriate to the execution environment.
The current Compose PostgreSQL service does not publish a host port.

#### Configuration rules

- Supported driver names are `sqlite` and `postgresql+psycopg`.
- Without database settings, the development default is
  `sqlite:///portfolio.db`.
- A complete connection URL cannot be combined with any of the
  five PostgreSQL component settings.
- Missing or blank required settings are rejected.
- Explicit ports must be between `1` and `65535`.
- Unsupported database drivers are rejected during configuration.
- Existing process environment variables take precedence over
  same-named values in the project `.env` file.
- Set `PYTHON_DOTENV_DISABLED=1` to disable Python dotenv loading.

The API and migration processes should target the same database
using separate credentials. Use `portfolio_app` for application
requests and `portfolio_migrator` for schema migrations.

The current Compose API still uses SQLite. Migrating existing data
and configuring PostgreSQL credentials for the Compose API are
upcoming milestones.

#### Migration checks

```bash
python -m alembic current
python -m alembic heads
python -m alembic check
```

`current` reports the connected database revision. `heads` reports
the latest revisions available in the repository. `check` verifies
whether Alembic detects pending schema changes through autogeneration.

The current migration head is `4f0d8b2c6a91`.

Regular account registration is available at `POST /users`. After creating a local account, an operator can grant it admin access in the same development database by setting its `users.is_admin` value to true. Use `POST /users/login` to obtain the Bearer token for the admin endpoints.

### 3. Connect to Garage for image operations

For a new instance, follow the [Garage quick start](https://garagehq.deuxfleurs.fr/documentation/quick-start/). The API running on the host expects the S3 endpoint at `http://127.0.0.1:3900` by default. Set `S3_ENDPOINT_URL` if your endpoint differs.

If you used the previous standalone Compose setup, keep your local `infra/garage/garage.toml` and the existing metadata and data volumes. Garage integration with the root Compose file is planned.

Provision the application bucket and grant a Garage key read and write access to it. For the real-storage integration tests, use a test bucket such as `portfolio-images-test` and grant the chosen key read and write access there as well. Export the access key ID and secret before starting Python. The [Garage CLI guide](https://garagehq.deuxfleurs.fr/documentation/quick-start/#manual-configuration) documents bucket and key provisioning. Local configuration and credentials should stay outside version control.

## Running the backend with Docker

The backend uses a single Python 3.12 image for the FastAPI server,
Alembic migrations, and the image cleanup command.

The application runs as a non-root user with UID 10001.
Local credentials, virtual environments, database files, and development
artifacts are excluded from the build context through `.dockerignore`.

The following smoke test uses Bash, Docker, Python 3, and curl.
It uses a fresh SQLite database in a named Docker volume.

### 1. Build the image

Run from the repository root.

```bash
sudo docker build -t portfolio-backend:local .
```

### 2. Prepare a temporary database volume

Run the following commands in the same Bash session.

```bash
smoke_volume="portfolio-db-smoke-$(date +%s)"
smoke_secret="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"

sudo docker volume create "$smoke_volume"

sudo docker run --rm --user 0 \
  --mount "type=volume,source=$smoke_volume,target=/data" \
  portfolio-backend:local chown 10001:10001 /data
```

The temporary initialization container grants the application user
write access to the volume. Subsequent containers use the image's
default non-root user.

### 3. Define a helper for the smoke test

```bash
run_portfolio_smoke() {
  sudo docker run --rm \
    --mount "type=volume,source=${smoke_volume:?},target=/data" \
    -e "SECRET_KEY=${smoke_secret:?}" \
    -e DATABASE_URL=sqlite:////data/portfolio.db \
    "$@"
}
```

The helper shares the same database volume and runtime configuration
across the following containers.

### 4. Apply database migrations

```bash
run_portfolio_smoke portfolio-backend:local \
  python -m alembic upgrade head

run_portfolio_smoke portfolio-backend:local \
  python -m alembic current
```

### 5. Run the cleanup command

This check uses an empty deletion queue and temporary credentials.
It does not exercise real object storage operations.

```bash
run_portfolio_smoke \
  -e AWS_EC2_METADATA_DISABLED=true \
  -e AWS_ACCESS_KEY_ID=test \
  -e AWS_SECRET_ACCESS_KEY=test \
  -e S3_ENDPOINT_URL=http://127.0.0.1:1 \
  portfolio-backend:local \
  python -m scripts.cleanup_images --limit 10
```

Expected output for an empty queue:

```text
Image cleanup: completed=0, failed=0
```

### 6. Start the API

```bash
run_portfolio_smoke \
  -p 127.0.0.1:8011:8000 \
  portfolio-backend:local
```

From a second terminal, verify the API.

```bash
curl -i http://127.0.0.1:8011/health/live
curl -i http://127.0.0.1:8011/health/ready
curl -i http://127.0.0.1:8011/projects
```

All three endpoints should return HTTP 200.

Stop the API with Ctrl+C. The named volume retains the SQLite database
after the containers are removed.

### 7. Verify database persistence

From the original Bash session, start another temporary container.

```bash
run_portfolio_smoke portfolio-backend:local \
  python -m alembic current
```

The database revision should remain at the migration head.

### Scope of this smoke test

This workflow verifies image execution, database migrations, SQLite
persistence, an empty cleanup queue, and basic HTTP responses.

PostgreSQL, Redis, and Garage integration require separate service
configuration. Production deployment and scheduled cleanup remain
upcoming milestones.

## PostgreSQL roles and permissions

The local PostgreSQL environment separates database administration,
schema migrations, and application access into three roles.

| Role | Responsibility |
|---|---|
| `postgres` | Database administration and initial provisioning |
| `portfolio_migrator` | Alembic migrations and ownership of application tables and sequences |
| `portfolio_app` | Application data access with explicitly granted privileges |

The application role receives table-specific permissions,
column-level update permissions, and sequence usage privileges.
It does not require ownership of application tables or access to
Alembic revision metadata.

### Database provisioning scripts

The PostgreSQL scripts are located in [`infra/postgres/`](infra/postgres/).

| Script | Purpose |
|---|---|
| [`roles.sql`](infra/postgres/roles.sql) | Creates missing roles, validates role attributes, and configures database and schema access |
| [`permissions.sql`](infra/postgres/permissions.sql) | Grants application permissions on existing tables, columns, and sequences |
| [`verify_permissions.sql`](infra/postgres/verify_permissions.sql) | Performs read-only checks of the expected database permission policy |

### Provisioning order

1. Start the PostgreSQL service.
2. Run `roles.sql` against `portfolio_dev`.
3. Configure passwords for newly created login roles.
4. Apply Alembic migrations as `portfolio_migrator`.
5. Run `permissions.sql`.
6. Run `verify_permissions.sql`.

The scripts are designed for the local `portfolio_dev` database.
Role creation preserves existing passwords. Newly created roles
require separate password provisioning for password authentication.

### Apply roles and schema permissions

```bash
docker compose exec -T db \
  psql -X -U postgres -d portfolio_dev -f - \
  < infra/postgres/roles.sql
```

### Apply application permissions

Run this after applying the database migrations.

```bash
docker compose exec -T db \
  psql -X -U postgres -d portfolio_dev -f - \
  < infra/postgres/permissions.sql
```

### Verify the permission policy

```bash
docker compose exec -T db \
  psql -X -U postgres -d portfolio_dev -f - \
  < infra/postgres/verify_permissions.sql
```

The verification script checks:

- Expected application role attributes and schema privileges.
- Separation between application and migration roles.
- Expected tables and sequences in the public schema.
- Table and sequence ownership.
- Required and prohibited table-level permissions.
- Column-level update restrictions.
- Sequence associations and usage permissions.
- Privilege delegation and role administration privileges.

The script runs in a read-only transaction and exits with a
non-zero status when a checked policy requirement fails.

New tables and sequences require an explicit review of the
permission policy and its verification rules.

Automatic database provisioning and application database
configuration are upcoming milestones.

## API overview

| Method and path | Access | Behavior |
| --- | --- | --- |
| `GET /health/live` | Public | Return `200` when the API process can answer HTTP requests |
| `GET /health/ready` | Public | Run `SELECT 1` on the configured database. Return `200` on success or `503` on a database error |
| `POST /users` | Public | Register an account |
| `POST /users/login` | Public | Sign in with form-encoded credentials |
| `GET /users/me` | Authenticated | Read the current user |
| `POST /users/refresh` | Refresh token | Rotate the refresh token and issue a new token pair |
| `POST /users/logout` | Refresh token | Revoke the session's refresh-token family |
| `GET /projects`, `GET /projects/{project_id}` | Public | Read published projects |
| `POST /projects`, `PATCH /projects/{project_id}`, `DELETE /projects/{project_id}` | Admin | Manage project records |
| `POST /projects/{project_id}/images` | Admin | Upload a multipart file in the `file` field |
| `GET /projects/{project_id}/images/{image_token}` | Public | Read image bytes for a published project |
| `DELETE /projects/{project_id}/images/by-id/{image_id}` | Admin | Delete an image record and queue cleanup, with an empty `204` response |

Login returns both tokens in the JSON response. Send the access token in
the `Authorization: Bearer <access_token>` header for protected routes.
Send the refresh token in the `refresh_token` JSON field for refresh
and logout. The HTTP tests also verify that supplying either token only
as a cookie does not satisfy these endpoints' authentication requirements.

Project titles and descriptions are plain-text fields in the JSON API.
Render these fields as text in the browser, for example with `textContent`
when using the DOM directly. The project detail HTTP test checks that the
API returns `application/json` and preserves the original field values.

The public image URL uses a UUID token. The administration endpoint uses the numeric image ID returned by the API, which also lets admins delete legacy image records that have no Garage storage key.

### Image lifecycle

1. **Upload.** The service validates the file, builds a unique object key, uploads the bytes, and records the image metadata. A database failure before commit triggers a compensating delete. If commit raises and the result is uncertain, the service logs the key and retains the file for investigation.
2. **Read.** The service verifies the image belongs to the requested project and the project is published. The API then reads the object and returns the bytes with the image's content type.
3. **Delete.** Single-image and whole-project deletion queue Garage objects in `pending_image_deletions`. The composite key `(bucket, storage_key)` records the exact object to remove after the database transaction has committed.

Run cleanup against the same application database and Garage instance:

```bash
python -m scripts.cleanup_images --limit 100
```

The command processes one batch and reports `completed` and `failed`. It exits with `0` when the batch reports no failures and `1` when any storage job fails. Jobs are removed after the file is deleted or Garage reports the key is already absent. Failed jobs stay available for a later run. A scheduler for recurring cleanup is a deployment task.

## Tests

Tests use pytest and FastAPI's TestClient. The shared SQLite fixture uses a temporary database per test. Separate tests exercise Alembic migrations, PostgreSQL transactions, Redis, and real Garage storage.

### Core project and image regression tests

```bash
python -m pytest -q \
  tests/test_projects_http.py tests/test_project_service.py \
  tests/test_project_images_http.py tests/test_image_service.py \
  tests/test_image_migration.py tests/test_storage_s3.py \
  tests/test_cleanup_images_cli.py
```

### PostgreSQL, Redis, and Garage integration

**PostgreSQL.** Start PostgreSQL and export `PG_TEST_DATABASE_URL`
for an existing, dedicated database named `portfolio_test_db`.

Confirm that the URL targets the test database before applying
migrations. The integration fixture checks the database name and
expects the schema to be at Alembic head.

Run the following commands in Bash from the repository root.

```bash
(
    set -e

    unset DB_HOST DB_PORT DB_NAME DB_USER DB_PASSWORD

    export PYTHON_DOTENV_DISABLED=1
    export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"

    export DATABASE_URL="${PG_TEST_DATABASE_URL:?Set PG_TEST_DATABASE_URL first}"

    python - <<'PY'
import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

url = make_url(os.environ["DATABASE_URL"])

if url.drivername != "postgresql+psycopg":
    raise RuntimeError("Expected PostgreSQL with Psycopg 3")

if url.database != "portfolio_test_db":
    raise RuntimeError("Expected portfolio_test_db")

engine = create_engine(url)

with engine.connect() as connection:
    name = connection.execute(
        text("SELECT current_database()")
    ).scalar_one()

if name != "portfolio_test_db":
    raise RuntimeError("Connected to an unexpected database")

print("Verified PostgreSQL test database")
PY

    python -m alembic upgrade head
    python -m alembic current
    python -m alembic check

    python -m pytest -q tests/test_postgres_refresh_integration.py
)
```

The subshell isolates temporary configuration changes from the
parent shell. Disabling dotenv loading prevents local PostgreSQL
component settings from conflicting with the test database URL.

The tests cover refresh rotation, reuse detection, logout, rollback, and concurrent transactions. The image cases cover both project-deletion orderings.

- When deletion locks the project first, the image insert waits, fails its foreign-key check, and triggers removal of the uploaded object.
- When the image insert commits first, deletion includes the committed image in the cleanup queue.

These two cases use real PostgreSQL locks and a mocked storage client.

**Redis.** Start a local Redis instance and point `REDIS_HOST` and `REDIS_PORT` to it. The suite includes live sliding-window checks and mocked failure handling.

```bash
python -m pytest -q tests/test_rate_limit.py
```

**Garage.** Run the opt-in test with Garage running and credentials authorized for the chosen test bucket. It checks both deleting a single image and deleting a project with two images. Each scenario uploads real files, checks the database queue, runs the CLI against the same temporary SQLite database, and verifies that the objects are gone.

```bash
GARAGE_TEST_BUCKET=portfolio-images-test AWS_EC2_METADATA_DISABLED=true \
  python -m pytest -q -rs tests/test_garage_image_integration.py
```

Without `GARAGE_TEST_BUCKET`, the live Garage cases are skipped. A complete `python -m pytest -q` run requires the dedicated PostgreSQL database and a reachable Redis service. The Garage cases are included when opted in.

### Continuous integration

The [Backend CI workflow](.github/workflows/ci.yml) runs for pull requests targeting `main` and pushes to `main`. Its `jobs` section lists the checks enabled on the branch you are viewing. Use the local commands above to run an integration suite on any branch containing its tests.

| Job | What it verifies |
| --- | --- |
| `tests` | Installs the pinned dependencies, checks SQLite migrations, starts Redis, and runs the backend suite. |
| `postgres-integration` | Starts PostgreSQL 16, creates `portfolio_test_db`, applies migrations using a complete connection URL, and runs the PostgreSQL integration tests. |
| `postgres-permissions` | Provisions PostgreSQL roles, applies migrations as `portfolio_migrator` using separate `DB_*` connection settings, verifies ownership and access restrictions, and checks repeatable permission provisioning. |
| `garage-integration` | Verifies the Garage 2.5.0 binary, starts a temporary single-node server, checks access to the test bucket, and runs both image cleanup scenarios. |
| `docker-smoke` | Builds the backend image, verifies the non-root runtime user and dependencies, applies SQLite migrations, checks the cleanup CLI, starts the API, and validates HTTP status codes and JSON responses. |

The Docker smoke test uses a temporary SQLite volume shared by
short-lived migration and cleanup containers and the API container.
It waits for database readiness with bounded retries before checking
the liveness, readiness, and public project-list endpoints.

The workflow collects API container logs when a check fails after
startup and attempts to remove the temporary container and volume
regardless of the test outcome.

The Docker job uses an empty cleanup queue. Real object storage
operations are verified separately by the Garage integration job.

### Local verification

| Check | Result |
| --- | --- |
| Fresh Python 3.12 environment | Dependency installation, SQLite migrations, and a real `GET /projects` request succeeded. |
| Backend suite with live Redis | **183 passed** with the PostgreSQL and Garage modules run separately. |
| PostgreSQL 16 integration | **20 passed** against a dedicated test database after applying all migrations. |
| Garage 2.5.0 integration | **2 passed** for single-image and whole-project cleanup. |

## Next milestones

1. Configure application and migration database credentials,
   migrate existing SQLite data to PostgreSQL, and connect the
   Compose API using the restricted `portfolio_app` role.
2. Extend Docker Compose with Redis, Garage, database migrations,
   service health checks, and startup dependencies.
3. Configure recurring image cleanup and operational monitoring.
4. Implement and verify database and object storage backup and restore
   procedures.
5. Review production configuration, secrets, logging, and browser security.
6. Configure Nginx as a reverse proxy with HTTPS and trusted proxy settings.
7. Evaluate load balancing across multiple application instances.
8. Add an image publishing and deployment workflow.
9. Complete production deployment and verify the deployed services.
10. Confirm the scope of Skills, Links, and the public frontend.
    Review CSRF and XSS protections against the final frontend design.

## Code map

- [`routers/`](routers/) and [`dependencies/`](dependencies/) contain HTTP routes, sessions, and authorization.
- [`services/`](services/) contains business rules and transaction boundaries.
- [`models/`](models/), [`schemas/`](schemas/), and [`alembic/`](alembic/) contain database models, API schemas, and migrations.
- [`security/`](security/) contains JWT, password, and Redis rate-limiting code.
- [`storage/`](storage/) and [`scripts/`](scripts/) contain the S3 adapter and image cleanup command.
- [`tests/`](tests/) contains unit, HTTP, migration, and integration tests.
- [`infra/postgres/`](infra/postgres/) contains PostgreSQL role provisioning, application permission grants, and automated permission verification.
- [`core/environment.py`](core/environment.py) loads the project environment file while preserving existing process environment values.
- [`core/database_config.py`](core/database_config.py) validates database settings, resolves connection URLs, rejects conflicting configuration sources, and enforces the supported driver policy.
- [`database.py`](database.py) creates SQLAlchemy engines and manages application database sessions.
