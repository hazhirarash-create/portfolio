import os

from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL
from sqlalchemy.orm import declarative_base, sessionmaker

from core.database_config import resolve_database_url
from core.environment import load_project_env


load_project_env()

DATABASE_URL = resolve_database_url(os.environ)


def create_db_engine(database_url: str | URL):
    db_engine = create_engine(
        database_url,
        echo=False,
    )

    if db_engine.dialect.name == "sqlite":

        @event.listens_for(db_engine, "connect")
        def enable_sqlite_foreign_keys(
            dbapi_connection,
            _connection_record,
        ):
            cursor = dbapi_connection.cursor()

            try:
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

    return db_engine


engine = create_db_engine(DATABASE_URL)

SessionLocal = sessionmaker(bind=engine)

Base = declarative_base()


def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
