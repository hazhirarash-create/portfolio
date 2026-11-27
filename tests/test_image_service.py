from io import BytesIO
from unittest.mock import MagicMock

from PIL import Image as PillowImage
from sqlalchemy.orm import Session

from core.config import S3_BUCKET_NAME
from models.models import Image, Project
from services.image_service import create_project_image
import pytest
from sqlalchemy import event
from botocore.exceptions import EndpointConnectionError


def test_create_project_image_uploads_file_and_commits_row(db_session):
    project = Project(
        title="Draft project",
        github_url="https://github.com/example/demo",
        is_published=False,
    )
    db_session.add(project)
    db_session.commit()
    project_id = project.id

    with BytesIO() as output:
        with PillowImage.new("RGB", (2, 2)) as source:
            source.save(output, format="PNG")
        data = output.getvalue()

    client = MagicMock()

    image = create_project_image(
        project_id=project_id,
        data=data,
        db=db_session,
        client=client,
    )

    assert image.id is not None

    with Session(bind=db_session.get_bind()) as check_db:
        saved_image = check_db.get(Image, image.id)
        assert saved_image is not None
        assert saved_image.project_id == project_id
        assert saved_image.content_type == "image/png"
        assert saved_image.size_bytes == len(data)

        assert saved_image.storage_key.startswith(f"projects/{project_id}/")
        image_token = saved_image.storage_key.rsplit("/", 1)[-1]
        assert saved_image.url == f"/projects/{project_id}/images/{image_token}"

        client.put_object.assert_called_once_with(
            Bucket=S3_BUCKET_NAME,
            Key=saved_image.storage_key,
            Body=data,
            ContentType="image/png",
        )

    client.delete_object.assert_not_called()

@pytest.mark.parametrize(
    "cleanup_fails",
    [False, True],
    ids=["cleanup-succeeds", "cleanup-fails"],
)
def test_create_project_image_removes_upload_when_flush_fails(
    db_session, caplog, cleanup_fails
):
    project = Project(
        title="Draft project",
        github_url="https://github.com/example/demo",
        is_published=False,
    )
    db_session.add(project)
    db_session.commit()
    project_id = project.id

    with BytesIO() as output:
        with PillowImage.new("RGB", (2, 2)) as source:
            source.save(output, format="PNG")
        data = output.getvalue()

    client = MagicMock()
    flush_error = RuntimeError("Simulated failure after INSERT")

    cleanup_error = EndpointConnectionError(
        endpoint_url="http://storage.example.invalid",
    )
    if cleanup_fails:
        client.delete_object.side_effect = cleanup_error

    def fail_after_flush(session, flush_context):
        client.put_object.assert_called_once()
        raise flush_error

    event.listen(db_session, "after_flush", fail_after_flush, once=True)

    with pytest.raises(RuntimeError) as exc_info:
        create_project_image(
            project_id=project_id,
            data=data,
            db=db_session,
            client=client,
        )

    assert exc_info.value is flush_error
    assert not db_session.in_transaction()

    uploaded_key = client.put_object.call_args.kwargs["Key"]
    client.delete_object.assert_called_once_with(
        Bucket=S3_BUCKET_NAME,
        Key=uploaded_key,
    )

    cleanup_logs = [
        record
        for record in caplog.records
        if record.getMessage().startswith("Could not clean up uploaded image")
    ]

    if cleanup_fails:
        assert len(cleanup_logs) == 1
        record = cleanup_logs[0]
        assert uploaded_key in record.getMessage()
        assert record.exc_info[1] is cleanup_error
    else:
        assert cleanup_logs == []

    with Session(bind=db_session.get_bind()) as check_db:
        assert check_db.query(Image).filter_by(project_id=project_id).count() == 0

@pytest.mark.parametrize(
    "commit_happened",
    [False, True],
    ids=["before-commit", "after-commit"],
)
def test_create_project_image_keeps_upload_when_commit_raises(
    db_session, monkeypatch, caplog, commit_happened
):
    project = Project(
        title="Draft project",
        github_url="https://github.com/example/demo",
        is_published=False,
    )
    db_session.add(project)
    db_session.commit()
    project_id = project.id

    with BytesIO() as output:
        with PillowImage.new("RGB", (2, 2)) as source:
            source.save(output, format="PNG")
        data = output.getvalue()

    client = MagicMock()
    original_commit = db_session.commit
    commit_error = ConnectionError("Simulated failure during commit")

    def fail_commit():
        if commit_happened:
            original_commit()
        raise commit_error

    monkeypatch.setattr(db_session, "commit", fail_commit)

    with pytest.raises(ConnectionError) as exc_info:
        create_project_image(
            project_id=project_id,
            data=data,
            db=db_session,
            client=client,
        )

    assert exc_info.value is commit_error
    assert not db_session.in_transaction()

    client.put_object.assert_called_once()
    uploaded_key = client.put_object.call_args.kwargs["Key"]
    client.delete_object.assert_not_called()
    assert uploaded_key in caplog.text

    with Session(bind=db_session.get_bind()) as check_db:
        saved_image = (
            check_db.query(Image)
            .filter_by(storage_key=uploaded_key)
            .one_or_none()
        )
        assert (saved_image is not None) == commit_happened


def test_create_project_image_does_not_save_row_when_upload_fails(db_session):
    project = Project(
        title="Draft project",
        github_url="https://github.com/example/demo",
        is_published=False,
    )
    db_session.add(project)
    db_session.commit()
    project_id = project.id

    with BytesIO() as output:
        with PillowImage.new("RGB", (2, 2)) as source:
            source.save(output, format="PNG")
        data = output.getvalue()

    client = MagicMock()
    upload_error = EndpointConnectionError(
        endpoint_url="http://storage.example.invalid",
    )
    client.put_object.side_effect = upload_error

    with pytest.raises(EndpointConnectionError) as exc_info:
        create_project_image(
            project_id=project_id,
            data=data,
            db=db_session,
            client=client,
        )

    assert exc_info.value is upload_error
    client.put_object.assert_called_once()
    client.delete_object.assert_not_called()

    with Session(bind=db_session.get_bind()) as check_db:
        assert check_db.query(Image).filter_by(project_id=project_id).count() == 0