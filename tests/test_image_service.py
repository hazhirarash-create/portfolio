from io import BytesIO
from unittest.mock import MagicMock, call

from PIL import Image as PillowImage
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.exc import IntegrityError
from sqlalchemy import event

from core.config import S3_BUCKET_NAME
from models.models import Image, Project, PendingImageDeletion
from services.image_service import (
    create_project_image,
    process_pending_image_deletion,
    process_pending_image_deletions,
    )
import pytest

from botocore.exceptions import ClientError, EndpointConnectionError
from exceptions.project_exceptions import ImageNotFoundError
from services.image_service import(
    get_project_image_for_admin,
    delete_project_image
    )
from datetime import datetime, timezone


def _create_image_for_deletion(db_session, storage_key):
    project = Project(
        title="Draft project",
        github_url="https://github.com/example/draft",
        is_published=False,
    )
    db_session.add(project)
    db_session.flush()

    image = Image(
        project_id=project.id,
        url="/images/sample.png",
        storage_key=storage_key,
    )
    db_session.add(image)
    db_session.flush()
    project_id, image_id = project.id, image.id
    db_session.commit()

    return project_id, image_id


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

@pytest.mark.parametrize(
    "case",
    ["draft", "legacy", "different-project", "missing-image"],
)
def test_get_project_image_for_admin_scopes_lookup_to_project(db_session, case):
    project = Project(
        title="Draft project",
        github_url="https://github.com/example/draft",
        is_published=False,
    )
    other_project = Project(
        title="Other project",
        github_url="https://github.com/example/other",
        is_published=True,
    )
    db_session.add_all([project, other_project])
    db_session.flush()

    storage_key = None if case == "legacy" else f"projects/{project.id}/sample"
    image = Image(
        project_id=project.id,
        url="/images/sample.png",
        storage_key=storage_key,
    )
    db_session.add(image)
    db_session.commit()

    requested_project_id = (
        other_project.id if case == "different-project" else project.id
    )
    requested_image_id = image.id + 1 if case == "missing-image" else image.id

    if case in {"different-project", "missing-image"}:
        with pytest.raises(ImageNotFoundError):
            get_project_image_for_admin(
                project_id=requested_project_id,
                image_id=requested_image_id,
                db=db_session,
            )
    else:
        found = get_project_image_for_admin(
            project_id=requested_project_id,
            image_id=requested_image_id,
            db=db_session,
        )
        assert found.id == image.id
        assert found.project_id == project.id
        assert found.storage_key == storage_key

@pytest.mark.parametrize(
    "storage_key",
    ["projects/sample/cover", None],
    ids=["garage-image", "legacy-image"]
)
def test_delete_project_image_commits_row_removal_and_cleanup_job(
    db_session,
    storage_key
):
    project_id, image_id = _create_image_for_deletion(db_session, storage_key)

    delete_project_image(project_id=project_id, image_id=image_id, db=db_session)

    with Session(bind=db_session.get_bind()) as check_db:
        assert check_db.get(Image, image_id) is None

        if storage_key is None:
            assert check_db.query(PendingImageDeletion).count() == 0
        else:
            job = check_db.get(
                PendingImageDeletion,
                (S3_BUCKET_NAME, storage_key),
            )
            assert job is not None

def test_delete_project_image_rejects_a_different_project(db_session):
    _, image_id = _create_image_for_deletion(db_session, "projects/sample/cover")

    other_project = Project(
        title="Other project",
        github_url="https://github.com/example/other",
        is_published=True,
    )
    db_session.add(other_project)
    db_session.commit()
    other_project_id = other_project.id

    with pytest.raises(ImageNotFoundError):
        delete_project_image(
            project_id=other_project_id,
            image_id=image_id,
            db=db_session,
        )

    with Session(bind=db_session.get_bind()) as check_db:
        assert check_db.get(Image, image_id) is not None
        assert check_db.query(PendingImageDeletion).count() == 0

def test_delete_project_image_rolls_back_when_cleanup_job_insert_fails(
    db_session,
):
    storage_key = "projects/sample/cover"
    project_id, image_id = _create_image_for_deletion(db_session, storage_key)

    db_session.add(
        PendingImageDeletion(bucket=S3_BUCKET_NAME, storage_key=storage_key)
    )
    db_session.commit()

    with pytest.raises(IntegrityError):
        delete_project_image(
            project_id=project_id,
            image_id=image_id,
            db=db_session,
        )

    assert not db_session.in_transaction()

    with Session(bind=db_session.get_bind()) as check_db:
        image = check_db.get(Image, image_id)
        assert image is not None
        assert image.storage_key == storage_key
        assert check_db.query(PendingImageDeletion).count() == 1

def test_process_pending_image_deletion_removes_only_requested_job(db_session):
    bucket = "image-bucket"
    other_bucket = "other-image-bucket"
    storage_key = "projects/12/cover"

    db_session.add_all(
        [
            PendingImageDeletion(bucket=bucket, storage_key=storage_key),
            PendingImageDeletion(bucket=other_bucket, storage_key=storage_key),
        ]
    )
    db_session.commit()
    client = MagicMock()

    completed = process_pending_image_deletion(
        bucket=bucket,
        storage_key=storage_key,
        db=db_session,
        client=client,
    )

    assert completed is True

    with Session(bind=db_session.get_bind()) as check_db:
        assert check_db.get(PendingImageDeletion, (bucket, storage_key)) is None
        assert check_db.get(
            PendingImageDeletion, (other_bucket, storage_key)
        ) is not None

    repeated = process_pending_image_deletion(
        bucket=bucket,
        storage_key=storage_key,
        db=db_session,
        client=client,
    )

    assert repeated is False
    client.delete_object.assert_called_once_with(Bucket=bucket, Key=storage_key)


def test_process_pending_image_deletion_can_retry_after_connection_error(
    db_session,
):
    bucket = "image-bucket"
    storage_key = "projects/12/cover"

    db_session.add(
        PendingImageDeletion(bucket=bucket, storage_key=storage_key)
    )
    db_session.commit()

    client = MagicMock()
    connection_error = EndpointConnectionError(
        endpoint_url="http://storage.example.invalid",
    )
    client.delete_object.side_effect = connection_error

    with pytest.raises(EndpointConnectionError) as exc_info:
        process_pending_image_deletion(
            bucket=bucket,
            storage_key=storage_key,
            db=db_session,
            client=client,
        )

    assert exc_info.value is connection_error
    assert not db_session.in_transaction()
    client.delete_object.assert_called_once_with(Bucket=bucket, Key=storage_key)

    engine = db_session.get_bind()

    with Session(bind=engine) as check_db:
        assert check_db.get(
            PendingImageDeletion, (bucket, storage_key)
        ) is not None

    client.delete_object.side_effect = None

    with Session(bind=engine) as retry_db:
        completed = process_pending_image_deletion(
            bucket=bucket,
            storage_key=storage_key,
            db=retry_db,
            client=client,
        )

    assert completed is True
    assert client.delete_object.call_count == 2
    client.delete_object.assert_called_with(Bucket=bucket, Key=storage_key)

    with Session(bind=engine) as check_db:
        assert check_db.get(PendingImageDeletion, (bucket, storage_key)) is None

def test_process_pending_image_deletion_retries_after_queue_commit_failure(
    db_session,
):
    bucket = "image-bucket"
    storage_key = "projects/12/cover"
    job_key = (bucket, storage_key)

    db_session.add(
        PendingImageDeletion(bucket=bucket, storage_key=storage_key)
    )
    db_session.commit()

    client = MagicMock()
    missing_object = ClientError(
        {"Error": {"Code": "NoSuchKey", "Message": "Object not found"}},
        "DeleteObject",
    )
    client.delete_object.side_effect = [None, missing_object]

    commit_error = RuntimeError("Simulated queue commit failure")

    def fail_queue_commit(session):
        client.delete_object.assert_called_once_with(
            Bucket=bucket,
            Key=storage_key,
        )
        assert session.get(PendingImageDeletion, job_key) is None
        raise commit_error

    event.listen(db_session, "before_commit", fail_queue_commit, once=True)

    with pytest.raises(RuntimeError) as exc_info:
        process_pending_image_deletion(
            bucket=bucket,
            storage_key=storage_key,
            db=db_session,
            client=client,
        )

    assert exc_info.value is commit_error
    assert not db_session.in_transaction()

    engine = db_session.get_bind()
    with Session(bind=engine) as check_db:
        assert check_db.get(PendingImageDeletion, job_key) is not None

    with Session(bind=engine) as retry_db:
        completed = process_pending_image_deletion(
            bucket=bucket,
            storage_key=storage_key,
            db=retry_db,
            client=client,
        )

    assert completed is True
    assert client.delete_object.call_count == 2
    client.delete_object.assert_called_with(Bucket=bucket, Key=storage_key)

    with Session(bind=engine) as check_db:
        assert check_db.get(PendingImageDeletion, job_key) is None

def test_process_pending_image_deletions_respects_batch_limit_and_continues(
    db_session,
    caplog,
):
    bucket = "image-bucket"
    first_key = "projects/12/a"
    second_key = "projects/12/b"
    newer_key = "projects/12/0-new"
    older_time = datetime(2025, 1, 1, tzinfo=timezone.utc)
    newer_time = datetime(2025, 1, 2, tzinfo=timezone.utc)

    db_session.add_all(
        [
            PendingImageDeletion(
                bucket=bucket, storage_key=newer_key, created_at=newer_time
            ),
            PendingImageDeletion(
                bucket=bucket, storage_key=second_key, created_at=older_time
            ),
            PendingImageDeletion(
                bucket=bucket, storage_key=first_key, created_at=older_time
            ),
        ]
    )
    db_session.commit()
    session_factory = sessionmaker(bind=db_session.get_bind())

    client = MagicMock()
    client.delete_object.side_effect = [
        EndpointConnectionError(endpoint_url="http://storage.example.invalid"),
        None,
    ]

    completed, failed = process_pending_image_deletions(
        session_factory=session_factory,
        client=client,
        limit=2,
    )

    assert (completed, failed) == (1, 1)
    assert client.delete_object.call_args_list == [
        call(Bucket=bucket, Key=first_key),
        call(Bucket=bucket, Key=second_key),
    ]
    assert first_key in caplog.text

    with session_factory() as check_db:
        assert check_db.get(PendingImageDeletion, (bucket, first_key)) is not None
        assert check_db.get(PendingImageDeletion, (bucket, second_key)) is None
        assert check_db.get(PendingImageDeletion, (bucket, newer_key)) is not None

def test_process_pending_image_deletions_returns_zero_for_empty_queue(db_session):
    session_factory = sessionmaker(bind=db_session.get_bind())
    client = MagicMock()

    assert process_pending_image_deletions(session_factory, client) == (0, 0)
    client.delete_object.assert_not_called()


def test_process_pending_image_deletions_rejects_nonpositive_limit(db_session):
    session_factory = sessionmaker(bind=db_session.get_bind())
    client = MagicMock()

    with pytest.raises(ValueError, match="limit must be positive"):
        process_pending_image_deletions(session_factory, client, limit=0)

    client.delete_object.assert_not_called()