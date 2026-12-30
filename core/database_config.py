from collections.abc import Mapping

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

SUPPORTED_DRIVERS = (
    "sqlite",
    "postgresql+psycopg",
)

POSTGRES_KEYS = (
    "DB_HOST",
    "DB_PORT",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
)

def required_value(env: Mapping[str, str], key: str) -> str:
    value = env.get(key)

    if value is None or not value.strip():
        raise RuntimeError(f"{key} must be set to a non-blank value")

    return value


def build_postgres_url(env: Mapping[str, str]) -> URL:
    raw_port = required_value(env, "DB_PORT")

    try:
        port = int(raw_port)
    except ValueError:
        raise RuntimeError(
            "DB_PORT must be an integer from 1 to 65535"
        ) from None

    if not 1 <= port <= 65535:
        raise RuntimeError(
            "DB_PORT must be an integer from 1 to 65535"
        )

    return URL.create(
        drivername="postgresql+psycopg",
        username=required_value(env, "DB_USER"),
        password=required_value(env, "DB_PASSWORD"),
        host=required_value(env, "DB_HOST"),
        port=port,
        database=required_value(env, "DB_NAME"),
    )


def resolve_database_url(env: Mapping[str, str]) -> URL:
    has_url = "DATABASE_URL" in env
    has_parts = any(key in env for key in POSTGRES_KEYS)

    if has_url and has_parts:
        raise RuntimeError(
            "DATABASE_URL conflicts with DB_* settings"
        )

    if has_parts:
        return build_postgres_url(env)

    if has_url:
        raw_url = required_value(env, "DATABASE_URL")

        try:
            url = make_url(raw_url)
        except (ArgumentError, ValueError):
            raise RuntimeError("Invalid DATABASE_URL") from None

        if url.drivername not in SUPPORTED_DRIVERS:
            raise RuntimeError("Unsupported DATABASE_URL driver")

        if url.port is not None and not 1 <= url.port <= 65535:
            raise RuntimeError("Invalid DATABASE_URL port")

        return url

    return make_url("sqlite:///portfolio.db")
