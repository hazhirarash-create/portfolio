import subprocess
import sys
from pathlib import Path


def test_alembic_uses_postgres_parts(tmp_path):
    root = Path(__file__).resolve().parents[1]

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(root / "alembic.ini"),
            "upgrade",
            "19fc0e5404d9",
            "--sql",
        ],
        cwd=tmp_path,
        env={
            "PYTHONPATH": str(root),
            "PYTHON_DOTENV_DISABLED": "1",
            "DB_HOST": "db.invalid",
            "DB_PORT": "5432",
            "DB_NAME": "portfolio_dev",
            "DB_USER": "portfolio_migrator",
            "DB_PASSWORD": "fake@pass%word",
        },
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 0, result.stderr
    assert "id SERIAL NOT NULL" in result.stdout
