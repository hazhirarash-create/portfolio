from io import BytesIO
from unittest.mock import Mock

from PIL import Image as PillowImage

from core.config import S3_BUCKET_NAME
from models.models import Image, Project
from routers import projects as projects_router
from security.jwt_handler import create_access_token


def test_admin_can_upload_image_to_draft_project(
    http_client, db_session, test_user, monkeypatch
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

    with BytesIO() as output:
        with PillowImage.new("RGB", (2, 2)) as source:
            source.save(output, format="PNG")
        png_data = output.getvalue()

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