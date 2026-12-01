from io import BytesIO
from unittest.mock import Mock
from uuid import UUID, uuid4
from PIL import Image as PillowImage
import pytest

from core.config import S3_BUCKET_NAME
from models.models import Image, PendingImageDeletion, Project
from routers import projects as projects_router
from security.jwt_handler import create_access_token
from botocore.exceptions import EndpointConnectionError

from sqlalchemy.orm import Session

from services.image_service import MAX_IMAGE_SIZE_BYTES

@pytest.fixture
def png_data():
    with BytesIO() as output:
        with PillowImage.new("RGB", (2, 2)) as source:
            source.save(output, format="PNG")
        return output.getvalue()

def test_admin_can_upload_image_to_draft_project(
    http_client, db_session, test_user, monkeypatch, png_data
):
    project = Project(
        title="Draft project",
        github_url="https://github.com/example/demo",
        is_published=False,
    )
    test_user.is_admin = True
    db_session.add(project)
    db_session.commit()
    project_id = project.id
    access_token = create_access_token(user_id=test_user.id)

    storage_client = Mock()
    client_factory = Mock(return_value=storage_client)
    monkeypatch.setattr(projects_router, "create_s3_client", client_factory)

    response = http_client.post(
        f"/projects/{project_id}/images",
        headers={"Authorization": f"Bearer {access_token}"},
        files={"file": ("cover.png", png_data, "image/png")},
    )

    assert response.status_code == 201
    body = response.json()

    saved_image = db_session.get(Image, body["id"])
    assert saved_image is not None
    assert saved_image.project_id == project_id
    assert body == {
        "id": saved_image.id,
        "url": saved_image.url,
        "content_type": "image/png",
        "size_bytes": len(png_data),
    }

    client_factory.assert_called_once_with()
    storage_client.put_object.assert_called_once_with(
        Bucket=S3_BUCKET_NAME,
        Key=saved_image.storage_key,
        Body=png_data,
        ContentType="image/png",
    )
    storage_client.close.assert_called_once_with()


@pytest.mark.parametrize(
    "send_token, expected_status",
    [(False, 401), (True, 403)],
    ids=["missing_token", "regular_user"],
)
def test_image_upload_requires_admin(
    http_client, db_session, test_user, png_data, send_token, expected_status, monkeypatch
):
    project = Project(
        title="Draft project",
        github_url="https://github.com/example/demo",
        is_published=False,
    )
    db_session.add(project)
    db_session.commit()
    project_id = project.id

    headers = {}
    if send_token:
        token = create_access_token(user_id=test_user.id)
        headers["Authorization"] = f"Bearer {token}"

    client_factory = Mock()
    monkeypatch.setattr(projects_router, "create_s3_client", client_factory)

    response = http_client.post(
        f"/projects/{project_id}/images",
        headers=headers,
        files={"file": ("cover.png", png_data, "image/png")},
    )

    assert response.status_code == expected_status

    if send_token:
        assert response.json() == {"detail": "Admin access required"}

    else:
        assert response.headers["WWW-Authenticate"] == "Bearer"

    client_factory.assert_not_called()
    assert db_session.query(Image).filter_by(project_id=project_id).count() == 0

@pytest.mark.parametrize(
    ("case", "expected_status", "expected_detail", "factory_calls", "put_calls"),
    [
        ("missing-project", 404, "Project {project_id} not found", 1, 0),
        ("too-large", 413, "Image file exceeds the 5 MiB size limit", 0, 0),
        ("invalid-image", 422, "Image must be a readable JPEG or PNG", 1, 0),
        ("storage-unavailable", 503, "Image storage is unavailable", 1, 1),
    ],
    ids=["missing-project", "too-large", "invalid-image", "storage-unavailable"],
)
def test_admin_image_upload_errors(
    http_client,
    db_session,
    test_user,
    png_data,
    monkeypatch,
    case,
    expected_status,
    expected_detail,
    factory_calls,
    put_calls,
):
    test_user.is_admin = True
    project = Project(
        title="Draft project",
        github_url="https://github.com/example/demo",
        is_published=False,
    )
    db_session.add(project)
    db_session.commit()

    project_id = project.id
    data = png_data
    storage_client = Mock()

    if case == "missing-project":
        project_id += 1
    elif case == "too-large":
        data = b"x" * (MAX_IMAGE_SIZE_BYTES + 1)
    elif case == "invalid-image":
        data = b"not a PNG"
    elif case == "storage-unavailable":
        storage_client.put_object.side_effect = EndpointConnectionError(
            endpoint_url="http://storage.example.invalid",
        )

    client_factory = Mock(return_value=storage_client)
    monkeypatch.setattr(projects_router, "create_s3_client", client_factory)
    token = create_access_token(user_id=test_user.id)

    response = http_client.post(
        f"/projects/{project_id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("cover.png", data, "image/png")},
    )

    assert response.status_code == expected_status
    assert response.json() == {
        "detail": expected_detail.format(project_id=project_id),
    }
    assert client_factory.call_count == factory_calls
    assert storage_client.put_object.call_count == put_calls
    assert storage_client.close.call_count == factory_calls
    storage_client.delete_object.assert_not_called()
    assert db_session.query(Image).count() == 0

@pytest.mark.parametrize(
    ("is_published", "expected_status"),
    [(True, 200), (False, 404)],
    ids=["published", "draft"],
)
def test_public_image_endpoint_respects_project_publication(
    http_client, db_session, monkeypatch, png_data, is_published, expected_status
):
    project = Project(
        title="Project with image",
        github_url="https://github.com/example/demo",
        is_published=is_published,
    )
    db_session.add(project)
    db_session.flush()

    image_token = uuid4().hex
    storage_key = f"projects/{project.id}/{image_token}"
    image_url = f"/projects/{project.id}/images/{image_token}"

    db_session.add(
        Image(
            project_id=project.id,
            storage_key=storage_key,
            url=image_url,
            content_type="image/png",
            size_bytes=len(png_data),
        )
    )
    db_session.commit()

    storage_client = Mock()
    client_factory = Mock(return_value=storage_client)
    monkeypatch.setattr(projects_router, "create_s3_client", client_factory)

    with BytesIO(png_data) as storage_body:
        storage_client.get_object.return_value = {"Body": storage_body}

        response = http_client.get(image_url)

        assert response.status_code == expected_status
        if is_published:
            assert response.content == png_data
            assert response.headers["Content-Type"] == "image/png"
            assert response.headers["Cache-Control"] == "no-store"
            client_factory.assert_called_once_with()
            storage_client.get_object.assert_called_once_with(
                Bucket=S3_BUCKET_NAME,
                Key=storage_key,
            )
            assert storage_body.closed
            storage_client.close.assert_called_once_with()
        else:
            assert response.json() == {"detail": f"Image {image_token} not found"}
            client_factory.assert_not_called()
            storage_client.get_object.assert_not_called()

@pytest.mark.parametrize(
    ("case", "expected_status"),
    [
        ("missing-image", 404),
        ("different-project", 404),
        ("invalid-uuid", 422),
        ("storage-unavailable", 503),
    ],
)
def test_public_image_read_errors(
    http_client, db_session, monkeypatch, png_data, case, expected_status
):
    owner_project = Project(
        title="Image owner",
        github_url="https://github.com/example/owner",
        is_published=True,
    )
    other_project = Project(
        title="Other project",
        github_url="https://github.com/example/other",
        is_published=True,
    )
    db_session.add_all([owner_project, other_project])
    db_session.flush()

    owner_id = owner_project.id
    other_id = other_project.id
    image_token = uuid4().hex
    storage_key = f"projects/{owner_id}/{image_token}"

    db_session.add(
        Image(
            project_id=owner_id,
            storage_key=storage_key,
            url=f"/projects/{owner_id}/images/{image_token}",
            content_type="image/png",
            size_bytes=len(png_data),
        )
    )
    db_session.commit()

    requested_project_id = owner_id
    requested_token = image_token
    storage_client = Mock()

    if case == "missing-image":
        requested_token = uuid4().hex
    elif case == "different-project":
        requested_project_id = other_id
    elif case == "invalid-uuid":
        requested_token = "not-a-uuid"
    elif case == "storage-unavailable":
        storage_client.get_object.side_effect = EndpointConnectionError(
            endpoint_url="http://storage.example.invalid",
        )

    client_factory = Mock(return_value=storage_client)
    monkeypatch.setattr(projects_router, "create_s3_client", client_factory)

    response = http_client.get(
        f"/projects/{requested_project_id}/images/{requested_token}",
    )

    assert response.status_code == expected_status

    if expected_status == 404:
        assert response.json() == {
            "detail": f"Image {requested_token} not found",
        }
    elif expected_status == 422:
        errors = response.json()["detail"]
        assert any(error["loc"] == ["path", "image_token"] for error in errors)
    else:
        assert response.json() == {"detail": "Image storage is unavailable"}

    if case == "storage-unavailable":
        client_factory.assert_called_once_with()
        storage_client.get_object.assert_called_once_with(
            Bucket=S3_BUCKET_NAME,
            Key=storage_key,
        )
        storage_client.close.assert_called_once_with()
    else:
        client_factory.assert_not_called()
        storage_client.get_object.assert_not_called()

@pytest.mark.parametrize(
    ("case", "expected_status"),
    [
        ("admin", 204),
        ("missing-token", 401),
        ("regular-user", 403),
        ("different-project", 404),
    ],
)
def test_delete_project_image_http(
    http_client,
    db_session,
    test_user,
    monkeypatch,
    case,
    expected_status,
):
    owner = Project(
        title="Draft project",
        github_url="https://github.com/example/draft",
        is_published=False,
    )
    other = Project(
        title="Other project",
        github_url="https://github.com/example/other",
        is_published=True,
    )

    test_user.is_admin = case in {"admin", "different-project"}
    db_session.add_all([owner, other])
    db_session.flush()

    owner_id = owner.id
    other_id = other.id
    storage_key = f"projects/{owner_id}/{uuid4().hex}"

    image = Image(
        project_id=owner_id,
        url="/images/cover.png",
        storage_key=storage_key,
    )
    db_session.add(image)
    db_session.flush()
    image_id = image.id
    db_session.commit()

    client_factory = Mock()
    monkeypatch.setattr(projects_router, "create_s3_client", client_factory)

    headers = {}
    if case != "missing-token":
        token = create_access_token(user_id=test_user.id)
        headers["Authorization"] = f"Bearer {token}"

    requested_project_id = (
        other_id if case == "different-project" else owner_id
    )

    response = http_client.delete(
        f"/projects/{requested_project_id}/images/by-id/{image_id}",
        headers=headers,
    )

    assert response.status_code == expected_status

    if expected_status == 204:
        assert response.content == b""
    elif expected_status == 401:
        assert response.headers["WWW-Authenticate"] == "Bearer"
    elif expected_status == 403:
        assert response.json() == {"detail": "Admin access required"}
    else:
        assert response.json() == {"detail": f"Image {image_id} not found"}

    client_factory.assert_not_called()

    with Session(bind=db_session.get_bind()) as check_db:
        saved_image = check_db.get(Image, image_id)
        job = check_db.get(
            PendingImageDeletion,
            (S3_BUCKET_NAME, storage_key),
        )

        if expected_status == 204:
            assert saved_image is None
            assert job is not None
        else:
            assert saved_image is not None
            assert saved_image.project_id == owner_id
            assert job is None
