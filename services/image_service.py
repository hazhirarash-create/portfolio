from io import BytesIO
from uuid import uuid4

from PIL import Image
from sqlalchemy.orm import Session

from models.models import Image as ProjectImage
from services.project_service import get_project_by_id_for_admin
import logging

from botocore.client import BaseClient

from core.config import S3_BUCKET_NAME
from storage.s3 import delete_object, upload_object

class ImageValidationError(ValueError):
    pass

logger = logging.getLogger(__name__)

MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024

def validate_image_size(data: bytes) -> None:
    size_bytes = len(data)

    if size_bytes == 0:
        raise ImageValidationError("Image file is empty")

    if size_bytes > MAX_IMAGE_SIZE_BYTES:
        raise ImageValidationError("Image file exceeds the 5 MiB size limit")

MAX_IMAGE_PIXELS = 20_000_000

IMAGE_CONTENT_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
}

def validate_image_content(data: bytes) -> str:
    validate_image_size(data)

    try:
        with BytesIO(data) as source:
            with Image.open(source, formats=tuple(IMAGE_CONTENT_TYPES)) as image:
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ImageValidationError("Image exceeds the pixel limit")

                image.load()
                return IMAGE_CONTENT_TYPES[image.format]

    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ImageValidationError("Image must be a readable JPEG or PNG") from exc


def prepare_project_image(
    project_id: int,
    data: bytes,
    db: Session,
) -> ProjectImage:
    project = get_project_by_id_for_admin(project_id=project_id, db=db)
    content_type = validate_image_content(data)
    image_token = uuid4().hex

    return ProjectImage(
        project_id=project.id,
        storage_key=f"projects/{project.id}/{image_token}",
        url=f"/projects/{project.id}/images/{image_token}",
        content_type=content_type,
        size_bytes=len(data),
    )

def create_project_image(
    project_id: int,
    data: bytes,
    db: Session,
    client: BaseClient,
) -> ProjectImage:
    image = prepare_project_image(project_id=project_id, data=data, db=db)
    key = image.storage_key

    upload_object(
        client=client,
        bucket=S3_BUCKET_NAME,
        key=key,
        data=data,
        content_type=image.content_type,
    )

    try:
        db.add(image)
        db.flush()
    except Exception:
        try:
            db.rollback()
        finally:
            try:
                delete_object(client=client, bucket=S3_BUCKET_NAME, key=key)
            except Exception:
                logger.exception("Could not clean up uploaded image key=%s", key)
        raise

    try:
        db.commit()
    except Exception:
        logger.exception("Could not confirm image commit key=%s", key)
        db.rollback()
        raise

    return image