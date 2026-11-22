from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from database import create_db_engine


def test_image_metadata_migration_preserves_legacy_rows(tmp_path, monkeypatch):
    database_url = f"sqlite:///{tmp_path / 'image_migration.db'}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[1] / "alembic")
    )
    engine = create_db_engine(database_url)
    legacy_revision = "627a31e10de3"
    image_revision = "e7fd57ae8edd"

    try:
        command.upgrade(config, legacy_revision)
        with engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO projects "
                "(id, title, github_url, is_published, created_at, updated_at) "
                "VALUES (1, 'Legacy', 'https://github.com/example/legacy', "
                "true, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ))
            connection.execute(text(
                "INSERT INTO images (id, url, project_id) VALUES "
                "(1, '/images/legacy.png', 1), (2, '/images/legacy-2.png', 1)"
            ))

        command.upgrade(config, image_revision)

        with engine.begin() as connection:
            assert connection.execute(text(
                "SELECT url, project_id, storage_key, content_type, size_bytes "
                "FROM images ORDER BY id"
            )).all() == [
                ("/images/legacy.png", 1, None, None, None),
                ("/images/legacy-2.png", 1, None, None, None),
            ]
            connection.execute(text(
                "UPDATE images SET storage_key = 'projects/legacy.png', "
                "content_type = 'image/png', size_bytes = 1024 WHERE id = 1"
            ))

        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(text(
                "UPDATE images SET storage_key = 'projects/legacy.png' WHERE id = 2"
            ))

        command.downgrade(config, legacy_revision)

        with engine.connect() as connection:
            schema = inspect(connection)
            assert {column["name"] for column in schema.get_columns("images")} == {
                "id", "url", "project_id"
            }
            published = next(
                column for column in schema.get_columns("projects")
                if column["name"] == "is_published"
            )
            assert published["nullable"] is False
            assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
            assert connection.execute(text(
                "SELECT id, url, project_id FROM images ORDER BY id"
            )).all() == [(1, "/images/legacy.png", 1), (2, "/images/legacy-2.png", 1)]
    finally:
        engine.dispose()
