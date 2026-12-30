from pathlib import Path

from dotenv import load_dotenv


PROJECT_ENV = Path(__file__).resolve().parents[1] / ".env"


def load_project_env(path: Path = PROJECT_ENV) -> None:
    load_dotenv(dotenv_path=path, override=False)
