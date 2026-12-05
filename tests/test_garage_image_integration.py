import os
import subprocess
import sys
from contextlib import closing
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError
from PIL import Image as PillowImage
from sqlalchemy.orm import Session

from models.models import Image, PendingImageDeletion, Project
from security.jwt_handler import create_access_token
from services import image_service, project_service
from storage.s3 import create_s3_client


@pytest.mark.skipif(
    not os.getenv("GARAGE_TEST_BUCKET"),
    reason="Set GARAGE_TEST_BUCKET to run the real Garage integration test",
)
def test_upload_delete_and_cleanup_with_garage(
    http_client,
    db_session,
    test_user,
    monkeypatch,
):
    bucket = os.environ["GARAGE_TEST_BUCKET"]
    monkeypatch.setattr(image_service, "S3_BUCKET_NAME", bucket)

    project = Project(
        title="Garage integration project",
        github_url="https://github.com/example/garage-integration",
        is_published=False,
    )
    test_user.is_admin = True
    db_session.add(project)
    db_session.commit()
    project_id = project.id
    token = create_access_token(user_id=test_user.id)
    headers = {"Authorization": f"Bearer {token}"}

    image_token = uuid4()
    monkeypatch.setattr(image_service, "uuid4", lambda: image_token)
    storage_key = f"projects/{project_id}/{image_token.hex}"

    with BytesIO() as output:
        with PillowImage.new("RGB", (2, 2)) as source:
            source.save(output, format="PNG")
        png_data = output.getvalue()

    engine = db_session.get_bind()
    job_key = (bucket, storage_key)
    repo_root = Path(__file__).resolve().parents[1]

    with closing(create_s3_client()) as client:
        try:
            upload = http_client.post(
                f"/projects/{project_id}/images",
                headers=headers,
                files={"file": ("cover.png", png_data, "image/png")},
            )
            assert upload.status_code == 201, upload.text
            image_id = upload.json()["id"]

            head = client.head_object(Bucket=bucket, Key=storage_key)
            assert head["ContentLength"] == len(png_data)

            deletion = http_client.delete(
                f"/projects/{project_id}/images/by-id/{image_id}",
                headers=headers,
            )
            assert deletion.status_code == 204, deletion.text

            with Session(bind=engine) as check_db:
                assert check_db.get(Image, image_id) is None
                assert check_db.query(PendingImageDeletion).count() == 1
                assert check_db.get(PendingImageDeletion, job_key) is not None

            client.head_object(Bucket=bucket, Key=storage_key)

            result = subprocess.run(
                [sys.executable, "-m", "scripts.cleanup_images", "--limit", "1"],
                cwd=repo_root,
                env={
                    **os.environ,
                    "DATABASE_URL": str(engine.url),
                    "S3_BUCKET_NAME": bucket,
                },
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert result.returncode == 0, result.stderr
            assert "completed=1, failed=0" in result.stdout

            with Session(bind=engine) as check_db:
                assert check_db.get(PendingImageDeletion, job_key) is None

            with pytest.raises(ClientError) as exc_info:
                client.head_object(Bucket=bucket, Key=storage_key)

            metadata = exc_info.value.response["ResponseMetadata"]
            assert metadata["HTTPStatusCode"] == 404
        finally:
            client.delete_object(Bucket=bucket, Key=storage_key)

@pytest.mark.skipif(
    not os.getenv("GARAGE_TEST_BUCKET"),
    reason="Set GARAGE_TEST_BUCKET to run the real Garage integration test",
)
@pytest.mark.parametrize(
    "delete_whole_project",
    [False, True],
    ids=["single-image", "whole-project"],
)
def test_upload_delete_and_cleanup_with_garage(
    http_client,
    db_session,
    test_user,
    monkeypatch,
    delete_whole_project,
):
    bucket = os.environ["GARAGE_TEST_BUCKET"]
    monkeypatch.setattr(image_service, "S3_BUCKET_NAME", bucket)
    monkeypatch.setattr(project_service, "S3_BUCKET_NAME", bucket)

    project = Project(
        title="Garage integration project",
        github_url="https://github.com/example/garage-integration",
        is_published=False,
    )
    test_user.is_admin = True
    db_session.add(project)
    db_session.commit()
    project_id = project.id
    token = create_access_token(user_id=test_user.id)
    headers = {"Authorization": f"Bearer {token}"}

    image_count = 2 if delete_whole_project else 1
    image_tokens = [uuid4() for _ in range(image_count)]
    tokens = iter(image_tokens)
    monkeypatch.setattr(image_service, "uuid4", lambda: next(tokens))
    storage_keys = [
        f"projects/{project_id}/{image_token.hex}"
        for image_token in image_tokens
    ]

    with BytesIO() as output:
        with PillowImage.new("RGB", (2, 2)) as source:
            source.save(output, format="PNG")
        png_data = output.getvalue()

    engine = db_session.get_bind()
    expected_jobs = {(bucket, key) for key in storage_keys}
    repo_root = Path(__file__).resolve().parents[1]

    with closing(create_s3_client()) as client:
        try:
            image_ids = []

            for key in storage_keys:
                upload = http_client.post(
                    f"/projects/{project_id}/images",
                    headers=headers,
                    files={"file": ("cover.png", png_data, "image/png")},
                )
                assert upload.status_code == 201, upload.text
                image_ids.append(upload.json()["id"])

                head = client.head_object(Bucket=bucket, Key=key)
                assert head["ContentLength"] == len(png_data)

            if delete_whole_project:
                deletion = http_client.delete(
                    f"/projects/{project_id}",
                    headers=headers,
                )
                assert deletion.status_code == 200, deletion.text
            else:
                deletion = http_client.delete(
                    f"/projects/{project_id}/images/by-id/{image_ids[0]}",
                    headers=headers,
                )
                assert deletion.status_code == 204, deletion.text

            with Session(bind=engine) as check_db:
                for image_id in image_ids:
                    assert check_db.get(Image, image_id) is None

                project_was_deleted = check_db.get(Project, project_id) is None
                assert project_was_deleted == delete_whole_project

                jobs = {
                    (job.bucket, job.storage_key)
                    for job in check_db.query(PendingImageDeletion).all()
                }
                assert jobs == expected_jobs

            for key in storage_keys:
                client.head_object(Bucket=bucket, Key=key)

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scripts.cleanup_images",
                    "--limit",
                    str(image_count),
                ],
                cwd=repo_root,
                env={
                    **os.environ,
                    "DATABASE_URL": str(engine.url),
                    "S3_BUCKET_NAME": bucket,
                },
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert result.returncode == 0, result.stderr
            assert f"completed={image_count}, failed=0" in result.stdout

            with Session(bind=engine) as check_db:
                assert check_db.query(PendingImageDeletion).count() == 0

            for key in storage_keys:
                with pytest.raises(ClientError) as exc_info:
                    client.head_object(Bucket=bucket, Key=key)

                metadata = exc_info.value.response["ResponseMetadata"]
                assert metadata["HTTPStatusCode"] == 404
        finally:
            for key in storage_keys:
                client.delete_object(Bucket=bucket, Key=key)