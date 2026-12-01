from contextlib import closing
from uuid import UUID
from exceptions.project_exceptions import ImageNotFoundError

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from schemas.project import (
    ImageResponse,
    ProjectCreate,
    ProjectUpdate,
    ProjectResponse,
    ProjectListResponse
)
from sqlalchemy.orm import Session
from database import get_db
from models.models import Project, User
from services import image_service, project_service

from dependencies.auth import get_current_admin_user
from storage.s3 import create_s3_client, read_object
from core.config import S3_BUCKET_NAME


router = APIRouter(
    prefix="/projects",
    tags=["Projects"]
)


@router.get(
    "",
    response_model= ProjectListResponse
)
def get_projects(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db)
):

    projects, total = project_service.get_projects(page=page, limit=limit, db=db)

    return ProjectListResponse(
    projects=projects,
    total=total,
    page=page,
    limit=limit
)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(project_id: int, db:Session=Depends(get_db)):
    project = project_service.get_project_by_id(
    project_id=project_id,
    db=db
    )
    return project


@router.post("", response_model= ProjectResponse,
             status_code=status.HTTP_201_CREATED
             )
def create_project(project: ProjectCreate,
                   db: Session= Depends(get_db),
                   current_admin: User = Depends(get_current_admin_user)
                   ) -> Project:
    new_project = project_service.create_project(project=project,
                                                 db=db
                                                 )
    return new_project


@router.patch("/{project_id}", response_model= ProjectResponse)
def update_project(project_id : int,
                   project: ProjectUpdate,
                   db: Session = Depends(get_db),
                   current_admin: User = Depends(get_current_admin_user)
                   ) -> Project:
    existing_project = project_service.update_project(
        project_id=project_id,
        project=project,
        db=db
        )
    return existing_project



@router.delete("/{project_id}")
def delete_project(project_id: int,
                   db: Session=Depends(get_db),
                   current_admin: User = Depends(get_current_admin_user)
                  ) -> dict[str, str]:
    existing_project = project_service.delete_project(
         project_id= project_id,
         db = db
    )
    return {
    "message": "project deleted successfully"
}

@router.post(
    "/{project_id}/images",
    response_model=ImageResponse,
    status_code=status.HTTP_201_CREATED,
    )
def upload_project_image(
    project_id: int,
    file: UploadFile,
    db: Session = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user)
):
    limit = image_service.MAX_IMAGE_SIZE_BYTES
    data = file.file.read(limit + 1)

    if len(data) > limit:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Image file exceeds the 5 MiB size limit",
        )

    try:
        with closing(create_s3_client()) as client:
            return image_service.create_project_image(
                project_id=project_id,
                data=data,
                db=db,
                client=client,
            )
    except image_service.ImageValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Image storage is unavailable",
        ) from exc


@router.get(
    "/{project_id}/images/{image_token}",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}, "image/png": {}}}},
)
def get_project_image(
    project_id: int,
    image_token: UUID,
    db: Session = Depends(get_db),
) -> Response:
    try:
        image = image_service.get_public_project_image(
            project_id=project_id,
            image_token=image_token,
            db=db,
        )
    except ImageNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    try:
        with closing(create_s3_client()) as client:
            data = read_object(
                client=client,
                bucket=S3_BUCKET_NAME,
                key=image.storage_key,
            )
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Image storage is unavailable",
        ) from exc

    return Response(
        content=data,
        media_type=image.content_type or "application/octet-stream",
        headers={"Cache-Control": "no-store"},
    )

@router.delete(
    "/{project_id}/images/by-id/{image_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_project_image(
    project_id: int,
    image_id: int,
    db: Session = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
) -> Response:
    try:
        image_service.delete_project_image(
            project_id=project_id,
            image_id=image_id,
            db=db,
        )
    except ImageNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return Response(status_code=status.HTTP_204_NO_CONTENT)