import os
import subprocess
import sys
from pathlib import Path

import pytest

def import_config(env):
    return subprocess.run(
        [sys.executable, "-c", "import core.config"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )

@pytest.mark.parametrize(
    "secret_key",
    [None, "", "   "],
    ids=["missing", "empty", "whitespace"],
)
def test_config_rejects_missing_or_blank_secret_key(secret_key):
    env = os.environ.copy()
    env["PYTHON_DOTENV_DISABLED"] = "1"

    if secret_key is None:
        env.pop("SECRET_KEY", None)
    else:
        env["SECRET_KEY"] = secret_key

    result = import_config(env)

    assert result.returncode != 0
    assert "SECRET_KEY must be set to a non-blank value" in result.stderr

@pytest.mark.parametrize(
    "name",
    ["ACCESS_TOKEN_EXPIRE_MINUTES", "REFRESH_TOKEN_EXPIRE_DAYS"],
)
@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_config_rejects_invalid_token_lifetime(name, value):
    env = os.environ.copy()
    env["PYTHON_DOTENV_DISABLED"] = "1"
    env["SECRET_KEY"] = "portfolio-ci-test-signing-key-not-for-production"
    env.update(
        ACCESS_TOKEN_EXPIRE_MINUTES="30",
        REFRESH_TOKEN_EXPIRE_DAYS="7"
        )
    env[name] = value

    result = import_config(env)

    assert result.returncode != 0
    assert f"{name} must be a positive integer" in result.stderr

@pytest.mark.parametrize(
    "name",
    ["REDIS_CONNECT_TIMEOUT", "REDIS_SOCKET_TIMEOUT"],
)
@pytest.mark.parametrize("value", ["0", "-1", "abc", "inf", "nan"])
def test_config_rejects_invalid_redis_timeout(name, value):
    env = os.environ.copy()
    env["PYTHON_DOTENV_DISABLED"] = "1"
    env["SECRET_KEY"] = "portfolio-ci-test-signing-key-not-for-production"
    env.update(
        redis_connect_timeout="1",
        redis_socket_timeout="1",
        )
    env[name] = value
    result = import_config(env)

    assert result.returncode != 0
    assert f"{name} must be a finite number greater than zero" in result.stderr