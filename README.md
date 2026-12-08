# FastAPI Portfolio

A backend for a developer portfolio. Visitors can browse published projects and their images. Administrators can manage projects and upload or delete images. The project demonstrates REST API design, authentication, relational data modeling, transaction handling, and integration with PostgreSQL, Redis, and S3-compatible storage.

## Current status

The core API and the project image lifecycle are implemented. The upload, deletion, and cleanup paths have been exercised against a local Garage instance. PostgreSQL integration tests cover refresh-token transactions and a concurrent project deletion and image upload. The frontend and production deployment are upcoming milestones.

## Features

- **Projects** use published and draft states. Public lists have pagination and deterministic ordering by creation time and ID. The list loads related images with `selectinload`, and query-count tests cover the N+1 behavior.
- **Authentication** includes registration, password hashing, a common-password policy, and a breached-password lookup. Login issues access and refresh JWTs. Refresh tokens rotate, and reuse revokes the active tokens in the same family. Logout revokes the session's refresh-token family.
- **Authorization** separates public reads from administrative writes. Protected routes use Bearer authentication.
- **Login rate limiting** uses a Redis sorted set and an atomic Lua script. The default is five attempts per IP per 60 seconds. Rejected requests return `429` with `Retry-After`. The current policy allows login to proceed when Redis reports an error.
- **Project images** accept JPEG and PNG up to 5 MiB and 20 million pixels. Pillow validates the file contents. Garage stores the bytes, and the database records the project, storage key, content type, size, and response URL. Admins can add images to drafts. Public image reads require a published project.
- **Image cleanup** uses a durable database queue. Deleting an image or its project removes the affected database records and enqueues the associated Garage keys in the same transaction. A CLI command processes the pending jobs and leaves failed jobs available for retry.

SQLite is the default development database, with foreign keys enabled by the application. PostgreSQL is supported through Psycopg. Alembic manages the schema. Project and image records use hard deletion.

## Local development

Run the Python application and cleanup command from a virtual environment. Garage already has a Compose service for local object storage. Packaging the API and cleanup command in Docker comes after the local workflow is reproducible.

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
| `DATABASE_URL` | Application and Alembic database URL. Defaults to `sqlite:///portfolio.db`. Export it before starting the API, Alembic, or the CLI when using PostgreSQL. |
| `REDIS_HOST`, `REDIS_PORT` | Login rate limiter endpoint. Default to `localhost:6379`. |
| `REDIS_CONNECT_TIMEOUT`, `REDIS_SOCKET_TIMEOUT` | Redis timeouts in seconds. Both default to `1`. |
| `S3_ENDPOINT_URL`, `S3_REGION`, `S3_BUCKET_NAME` | Garage endpoint, signing region, and application bucket. Default to `http://127.0.0.1:3900`, `garage`, and `portfolio-images`. |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Garage access key pair read by Boto3. Export them in the shell that runs the API, CLI, or integration test. |

For a local development session, generate a signing secret and apply migrations before starting the API.

```bash
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
python -m alembic upgrade head
python -m uvicorn main:app --reload
```

Open [Swagger UI](http://127.0.0.1:8000/docs) to explore the API. The generated signing secret lasts for that shell session. Use a stable secret for an environment where issued tokens need to remain valid across restarts. curl -i http://127.0.0.1:8000/projects

For PostgreSQL development, provision a database and a role with schema access, then export its `postgresql+psycopg://...` connection URL as `DATABASE_URL` before running the migration and API commands. `python -m alembic current` shows the connected database revision. `python -m alembic heads` shows the latest revision in the repo, currently **`4f0d8b2c6a91`**.

Regular account registration is available at `POST /users`. After creating a local account, an operator can grant it admin access in the same development database by setting its `users.is_admin` value to true. Use `POST /users/login` to obtain the Bearer token for the admin endpoints.

### 3. Start Garage for image operations

Create a local `infra/garage/garage.toml` using the [Garage configuration guide](https://garagehq.deuxfleurs.fr/documentation/quick-start/). The [Compose file](infra/garage/compose.yaml) mounts it as `/etc/garage.toml`, persists metadata at `/var/lib/garage/meta` and object data at `/var/lib/garage/data`, and publishes the S3 port at `127.0.0.1:3900`.

```bash
docker compose -f infra/garage/compose.yaml up -d garage
docker compose -f infra/garage/compose.yaml ps garage
```

Provision the application bucket and grant a Garage key read and write access to it. For the real-storage integration tests, use a test bucket such as `portfolio-images-test` and grant the chosen key read and write access there as well. Export the access key ID and secret before starting Python. The [Garage CLI guide](https://garagehq.deuxfleurs.fr/documentation/quick-start/#manual-configuration) documents bucket and key provisioning. Local configuration and credentials should stay outside version control.

## API overview

| Method and path | Access | Behavior |
| --- | --- | --- |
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

**PostgreSQL.** Start PostgreSQL and set `PG_TEST_DATABASE_URL` to an existing, dedicated database named **`portfolio_test_db`**. Confirm that the URL points to the test database before migrating it. The fixture checks the database name and requires that it be at Alembic head.

```bash
DATABASE_URL="$PG_TEST_DATABASE_URL" python -m alembic upgrade head
DATABASE_URL="$PG_TEST_DATABASE_URL" python -m alembic current
python -m pytest -q tests/test_postgres_refresh_integration.py
```

The test module covers refresh rotation, reuse, logout, rollback, and concurrency. The project deletion test verifies the ordering where deletion locks the project first and a concurrent image insert waits, fails its foreign-key check, and triggers storage compensation.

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

### Verification checkpoint

| Check | Result |
| --- | --- |
| Core project and image regression command above | **92 passed** in the current repository check |
| Full suite collection | **205 collected**. Collection checks discovery only. |
| Real Garage image and whole-project cleanup | **2 passed** on the local Garage setup during development |
| PostgreSQL project-delete race | **2 passed** on an isolated PostgreSQL 16 database with the current migration. The test mocks Storage and uses real database locks. |

## Next milestones

1. Finish PostgreSQL concurrency coverage for the reverse ordering where an image insert commits before project deletion acquires its lock. Verify migrations and integration tests as part of the local setup.
2. Confirm portfolio requirements for Skills and Links, and add the public frontend over the project and image API.
3. Make local setup reproducible with a dependency manifest, example configuration, and CI. Review secret handling, trusted proxy configuration, CORS, Redis outage behavior, health checks, and logging.
4. Package the FastAPI application and cleanup command with Docker after the local workflow is verified. Configure recurring cleanup, deployment infrastructure, HTTPS, and production smoke tests.

## Code map

- [`routers/`](routers/) and [`dependencies/`](dependencies/) contain HTTP routes, sessions, and authorization.
- [`services/`](services/) contains business rules and transaction boundaries.
- [`models/`](models/), [`schemas/`](schemas/), and [`alembic/`](alembic/) contain database models, API schemas, and migrations.
- [`security/`](security/) contains JWT, password, and Redis rate-limiting code.
- [`storage/`](storage/), [`scripts/`](scripts/), and [`infra/garage/`](infra/garage/) contain the S3 adapter, cleanup command, and local Garage configuration.
- [`tests/`](tests/) contains unit, HTTP, migration, and integration tests.
