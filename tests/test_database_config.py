import pytest

from core.database_config import (
    build_postgres_url,
    resolve_database_url,
)


@pytest.fixture
def db_env():
    return {
        "DB_HOST": "db",
        "DB_PORT": "5432",
        "DB_NAME": "portfolio_dev",
        "DB_USER": "portfolio_app",
        "DB_PASSWORD": " demo@:/#%+? ",
    }


def test_build_postgres_url(db_env):
    url = build_postgres_url(db_env)

    assert url.drivername == "postgresql+psycopg"
    assert url.host == "db"
    assert url.port == 5432
    assert url.database == "portfolio_dev"
    assert url.username == "portfolio_app"
    assert url.password == db_env["DB_PASSWORD"]


@pytest.mark.parametrize(
    "key",
    ["DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"],
)
def test_missing_setting(db_env, key):
    del db_env[key]

    with pytest.raises(RuntimeError, match=key):
        build_postgres_url(db_env)


@pytest.mark.parametrize("password", ["", "   "])
def test_blank_password(db_env, password):
    db_env["DB_PASSWORD"] = password

    with pytest.raises(RuntimeError, match="DB_PASSWORD"):
        build_postgres_url(db_env)


@pytest.mark.parametrize("port", ["abc", "-1", "0", "65536"])
def test_invalid_port(db_env, port):
    db_env["DB_PORT"] = port

    with pytest.raises(RuntimeError, match="DB_PORT"):
        build_postgres_url(db_env)


@pytest.mark.parametrize(
    ("raw_port", "expected"),
    [
        ("1", 1),
        ("65535", 65535),
    ],
)
def test_valid_port_boundaries(db_env, raw_port, expected):
    db_env["DB_PORT"] = raw_port

    url = build_postgres_url(db_env)

    assert url.port == expected

def test_default_database():
    url = resolve_database_url({})

    assert url.drivername == "sqlite"
    assert url.database == "portfolio.db"


def test_explicit_url():
    url = resolve_database_url(
        {"DATABASE_URL": "sqlite:////app/portfolio.db"}
    )

    assert url.database == "/app/portfolio.db"


def test_postgres_parts(db_env):
    assert resolve_database_url(db_env) == build_postgres_url(db_env)


@pytest.mark.parametrize(
    "key",
    ["DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"],
)
def test_conflict_even_with_one_empty_key(key):
    env = {
        "DATABASE_URL": "sqlite:///ci.db",
        key: "",
    }

    with pytest.raises(RuntimeError, match="conflicts"):
        resolve_database_url(env)


def test_conflict_precedes_validation(db_env):
    db_env["DATABASE_URL"] = ""

    with pytest.raises(RuntimeError, match="conflicts"):
        resolve_database_url(db_env)


def test_partial_settings_do_not_fall_back():
    with pytest.raises(RuntimeError, match="DB_PORT"):
        resolve_database_url({"DB_HOST": "db"})


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "invalid",
        "postgresql+psycopg://db:abc/dev",
        "postgresql+psycopg://db:65536/dev",
    ],
)
def test_invalid_database_url(raw):
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        resolve_database_url({"DATABASE_URL": raw})

@pytest.mark.parametrize(
    "raw",
    [
        "mysql://db/dev",
        "postgresql://db/dev",
        "postgresql+psycopg2://db/dev",
        "postgresql+asyncpg://db/dev",
        "sqlite+aiosqlite:///test.db",
    ],
)
def test_rejects_unsupported_driver(raw):
    with pytest.raises(
        RuntimeError,
        match="Unsupported DATABASE_URL driver",
    ):
        resolve_database_url({"DATABASE_URL": raw})


def test_accepts_encoded_postgres_url():
    raw = (
        "postgresql+psycopg://"
        "portfolio_app:demo%40test%25@db:5432/portfolio_dev"
    )

    url = resolve_database_url(
        {"DATABASE_URL": raw}
    )

    assert url.drivername == "postgresql+psycopg"
    assert url.password == "demo@test%"
    assert url.database == "portfolio_dev"
