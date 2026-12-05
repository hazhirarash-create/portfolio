from sqlalchemy.orm import Session, selectinload
from models.models import Project
from schemas.project import ProjectCreate, ProjectUpdate
from exceptions.project_exceptions import ProjectNotFoundError
from sqlalchemy import delete

from core.config import S3_BUCKET_NAME
from models.models import Image, PendingImageDeletion


def get_project_by_id(project_id:int, db:Session):
    project = (db.query(Project)
               .filter_by(id=project_id,
                          is_published=True)
               .first()
               )
    if project is None:
        raise ProjectNotFoundError(project_id)
    return project

def get_project_by_id_for_admin(
    project_id: int,
    db: Session,
):
    project = (
        db.query(Project)
        .filter_by(id=project_id)
        .first()
    )

    if project is None:
        raise ProjectNotFoundError(project_id)

    return project

def get_projects(page: int, limit:int, db:Session):
    total = (db.query(Project)
             .filter_by(is_published=True)
             .count()
             )
    offset = ((page - 1) * limit)
    projects =( db.query(Project)
               .options(selectinload(Project.images))
               .filter_by(is_published=True)
               .order_by(Project.created_at.desc(),
                         Project.id.desc())
               .limit(limit)
               .offset(offset)
               .all())
    return projects, total


def create_project(project:ProjectCreate, db:Session):
    new_project = Project(**project.model_dump())
    try:
        db.add(new_project)
        db.commit()
        db.refresh(new_project)
    except Exception:
        db.rollback()
        raise
    return new_project


def update_project(project_id: int, project:ProjectUpdate, db: Session):
    existing_project = get_project_by_id_for_admin(
        project_id=project_id,
        db=db
    )
    update_data = project.model_dump(exclude_unset=True)
    for key,value in update_data.items():
        setattr(existing_project, key, value)
    try:
        db.commit()
        db.refresh(existing_project)
    except Exception:
        db.rollback()
        raise
    return existing_project


def delete_project(project_id: int, db: Session) -> Project:
    try:
        existing_project = db.get(
            Project,
            project_id,
            with_for_update=True,
            )
        
        if existing_project is None:
            raise ProjectNotFoundError(project_id)

        storage_keys = db.scalars(
            delete(Image)
            .where(Image.project_id == project_id)
            .returning(Image.storage_key)
        ).all()

        deleted_project_id = db.scalar(
            delete(Project)
            .where(Project.id == project_id)
            .returning(Project.id)
        )
        if deleted_project_id is None:
            raise ProjectNotFoundError(project_id)

        db.add_all(
            PendingImageDeletion(bucket=S3_BUCKET_NAME, storage_key=key)
            for key in storage_keys
            if key is not None
        )
        db.commit()

    except Exception:
        db.rollback()
        raise

    return existing_project