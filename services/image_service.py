from io import BytesIO
from uuid import UUID, uuid4

from PIL import Image
from sqlalchemy.orm import Session, sessionmaker

from exceptions.project_exceptions import ImageNotFoundError
from models.models import Image as ProjectImage, Project
from services.project_service import get_project_by_id_for_admin
import logging

from botocore.exceptions import ClientError, BotoCoreError
from botocore.client import BaseClient

from core.config import S3_BUCKET_NAME
from storage.s3 import delete_object, upload_object

from sqlalchemy import delete, select
from models.models import PendingImageDeletion


class ImageValidationError(ValueError):
    pass

logger = logging.getLogger(__name__)


def get_project_image_for_admin(
    project_id: int,
    image_id: int,
    db: Session,
) -> ProjectImage:
    image = (
        db.query(ProjectImage)
        .filter_by(id=image_id, project_id=project_id)
        .one_or_none()
    )

    if image is None:
        raise ImageNotFoundError(str(image_id))

    return image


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

def get_public_project_image(
    project_id: int,
    image_token: UUID,
    db: Session,
) -> ProjectImage:
    storage_key = f"projects/{project_id}/{image_token.hex}"

    image = (
        db.query(ProjectImage)
        .join(ProjectImage.project)
        .filter(
            Project.id == project_id,
            Project.is_published.is_(True),
            ProjectImage.storage_key == storage_key,
        )
        .one_or_none()
    )

    if image is None:
        raise ImageNotFoundError(image_token.hex)

    return image

def delete_project_image(
    project_id: int,
    image_id: int,
    db: Session,
) -> None:
    
    statement = (
        delete(ProjectImage)
        .where(
            ProjectImage.id == image_id,
            ProjectImage.project_id == project_id,
        )
        .returning(ProjectImage.storage_key)
    )

    try:
        deleted_row = db.execute(statement).one_or_none()

        if deleted_row is None:
            raise ImageNotFoundError(str(image_id))

        if deleted_row.storage_key is not None:
            db.add(
                PendingImageDeletion(
                    bucket=S3_BUCKET_NAME,
                    storage_key=deleted_row.storage_key,
                )
            )

        db.commit()
    except Exception:
        db.rollback()
        raise 

def process_pending_image_deletion(
    bucket: str,
    storage_key: str,
    db: Session,
    client: BaseClient,
) -> bool:
    with db.begin():
        job = db.get(PendingImageDeletion, (bucket, storage_key))

        if job is None:
            return False

        try:
            delete_object(
                client=client,
                bucket=job.bucket,
                key=job.storage_key,
            )
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code")
            if error_code != "NoSuchKey":
                raise

        statement = delete(PendingImageDeletion).where(
            PendingImageDeletion.bucket == bucket,
            PendingImageDeletion.storage_key == storage_key,
        )
        db.execute(statement)

    return True


def process_pending_image_deletions(
    session_factory: sessionmaker[Session],
    client: BaseClient,
    limit: int = 100,
) -> tuple[int, int]:
    
    if limit < 1:
        raise ValueError("limit must be positive")

    statement = (
        select(
            PendingImageDeletion.bucket,
            PendingImageDeletion.storage_key,
        )
        .order_by(
            PendingImageDeletion.created_at,
            PendingImageDeletion.bucket,
            PendingImageDeletion.storage_key,
        )
        .limit(limit)
    )

    with session_factory() as db:
        jobs = db.execute(statement).all()

    completed = 0
    failed = 0

    for bucket, storage_key in jobs:
        try:
            with session_factory() as db:
                processed = process_pending_image_deletion(
                    bucket=bucket,
                    storage_key=storage_key,
                    db=db,
                    client=client,
                )
        except (BotoCoreError, ClientError):
            failed += 1
            logger.exception(
                "Image cleanup failed bucket=%s key=%s",
                bucket,
                storage_key,
            )
            continue

        if processed:
            completed += 1

    return completed, failed