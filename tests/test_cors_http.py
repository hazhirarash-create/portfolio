import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("origin", "expected_status", "expected_allowed_origin"),
    [
        ("http://localhost:3000", 200, "http://localhost:3000"),
        ("http://localhost:3001", 400, None),
    ],
    ids=["allowed-origin", "unlisted-origin"],
)
def test_cors_for_preflight_and_get(origin, expected_status, expected_allowed_origin):
    env = os.environ.copy()
    env["CORS_ALLOWED_ORIGINS"] = "http://localhost:3000"

    script = """
import json
import sys

from fastapi.testclient import TestClient
from main import app

origin = sys.argv[1]
header_name = "access-control-allow-origin"

with TestClient(app) as client:
    preflight = client.options(
        "/projects",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    actual = client.get("/health/live", headers={"Origin": origin})

print(json.dumps({
    "preflight": [preflight.status_code, preflight.headers.get(header_name)],
    "actual": [actual.status_code, actual.headers.get(header_name), actual.json()],
}))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, origin],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 0, result.stderr

    responses = json.loads(result.stdout)
    assert responses["preflight"] == [expected_status, expected_allowed_origin]
    assert responses["actual"] == [200, expected_allowed_origin, {"status": "ok"}]