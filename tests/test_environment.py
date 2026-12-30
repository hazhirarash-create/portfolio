import os

import pytest

from core.environment import load_project_env


@pytest.mark.parametrize(
    ("existing", "disabled", "expected"),
    [
        (None, False, "file"),
        ("shell", False, "shell"),
        ("", False, ""),
        (None, True, None),
    ],
)
def test_environment_precedence(
    tmp_path,
    monkeypatch,
    existing,
    disabled,
    expected,
):
    path = tmp_path / ".env"

    path.write_text(
        "PORTFOLIO_TEST_SOURCE=file\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(os, "environ", {})

    if existing is not None:
        monkeypatch.setenv(
            "PORTFOLIO_TEST_SOURCE",
            existing,
        )

    if disabled:
        monkeypatch.setenv(
            "PYTHON_DOTENV_DISABLED",
            "1",
        )

    load_project_env(path)

    assert os.getenv("PORTFOLIO_TEST_SOURCE") == expected
