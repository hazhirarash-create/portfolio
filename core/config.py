import os
from math import isfinite
from core.environment import load_project_env


load_project_env()

def read_positive_int(name: str, default: str) -> int:
    error_message = f"{name} must be a positive integer"

    try:
        value = int(os.getenv(name, default))
    except ValueError:
        raise RuntimeError(error_message) from None

    if value <= 0:
        raise RuntimeError(error_message)
    return value

def read_positive_float(name: str, default: str) -> float:
    error_message = f"{name} must be a finite number greater than zero"

    try:
        value = float(os.getenv(name, default))
    except ValueError:
        raise RuntimeError(error_message) from None

    if not isfinite(value) or value <= 0:
        raise RuntimeError(error_message)

    return value

SECRET_KEY = os.getenv("SECRET_KEY")
if SECRET_KEY is None or not SECRET_KEY.strip():
    raise RuntimeError("SECRET_KEY must be set to a non-blank value")

ALGORITHM = os.getenv("ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = read_positive_int("ACCESS_TOKEN_EXPIRE_MINUTES", "30")

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_CONNECT_TIMEOUT = read_positive_float("REDIS_CONNECT_TIMEOUT", "1")
REDIS_SOCKET_TIMEOUT = read_positive_float("REDIS_SOCKET_TIMEOUT", "1")

REFRESH_TOKEN_EXPIRE_DAYS = read_positive_int("REFRESH_TOKEN_EXPIRE_DAYS", "7")

# S3-compatible Object Storage (Garage)
S3_ENDPOINT_URL = os.getenv(
    "S3_ENDPOINT_URL",
    "http://127.0.0.1:3900",
)

S3_REGION = os.getenv(
    "S3_REGION",
    "garage",
)

S3_BUCKET_NAME = os.getenv(
    "S3_BUCKET_NAME",
    "portfolio-images",
)

CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]
