import sys
from unittest.mock import Mock

import pytest

from database import SessionLocal
from scripts import cleanup_images
from services import image_service
from storage import s3


@pytest.mark.parametrize(
    ("cli_args", "expected_limit", "failed", "expected_exit"),
    [([], 100, 0, 0), (["--limit", "7"], 7, 1, 1)],
    ids=["default-limit-success", "custom-limit-with-failure"],
)
def test_cleanup_command_reports_batch_result(
    monkeypatch, capsys, cli_args, expected_limit, failed, expected_exit
):
    client = Mock()
    factory = Mock(return_value=client)
    process_batch = Mock(return_value=(2, failed))

    monkeypatch.setattr(sys, "argv", ["cleanup_images", *cli_args])
    monkeypatch.setattr(s3, "create_s3_client", factory)
    monkeypatch.setattr(
        image_service,
        "process_pending_image_deletions",
        process_batch,
    )

    assert cleanup_images.main() == expected_exit

    factory.assert_called_once_with()
    process_batch.assert_called_once_with(
        session_factory=SessionLocal,
        client=client,
        limit=expected_limit,
    )
    client.close.assert_called_once_with()
    assert capsys.readouterr().out == (
        f"Image cleanup: completed=2, failed={failed}\n"
    )

def test_cleanup_command_rejects_invalid_limit_before_loading_config(
    monkeypatch, capsys,
):
    monkeypatch.setattr(sys, "argv", ["cleanup_images", "--limit", "0"])
    load_config = Mock()
    monkeypatch.setattr(cleanup_images, "load_project_env", load_config)

    with pytest.raises(SystemExit) as exc_info:
        cleanup_images.main()

    assert exc_info.value.code == 2
    assert "--limit must be positive" in capsys.readouterr().err
    load_config.assert_not_called()


def test_cleanup_command_closes_client_when_batch_raises(monkeypatch, capsys):
    client = Mock()
    error = RuntimeError("Simulated batch failure")

    monkeypatch.setattr(sys, "argv", ["cleanup_images"])
    monkeypatch.setattr(s3, "create_s3_client", Mock(return_value=client))
    monkeypatch.setattr(
        image_service,
        "process_pending_image_deletions",
        Mock(side_effect=error),
    )

    with pytest.raises(RuntimeError) as exc_info:
        cleanup_images.main()

    assert exc_info.value is error
    client.close.assert_called_once_with()
    assert capsys.readouterr().out == ""
