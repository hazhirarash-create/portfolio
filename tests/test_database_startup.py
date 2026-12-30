import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "first",
    ["database", "core.config"],
)
def test_engine_uses_project_env(tmp_path, first):
    root = Path(__file__).resolve().parents[1]

    shutil.copy(
        root / "database.py",
        tmp_path,
    )

    shutil.copytree(
        root / "core",
        tmp_path / "core",
    )

    (tmp_path / ".env").write_text(
        "DATABASE_URL=sqlite:///from_file.db\n",
        encoding="utf-8",
    )

    work = tmp_path / "work"
    work.mkdir()

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                f"import {first}; "
                "import database; "
                "print(database.engine.url.database)"
            ),
        ],
        cwd=work,
        env={
            "PYTHONPATH": str(tmp_path),
            "SECRET_KEY": "test-only",
        },
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "from_file.db"
