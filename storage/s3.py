
import boto3

from botocore.config import Config
from botocore.client import BaseClient

from core.config import (
    S3_ENDPOINT_URL,
    S3_REGION,
)


def create_s3_client() -> BaseClient:
    return boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT_URL,
        region_name=S3_REGION,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
        ),
    )

def upload_object(
    client: BaseClient,
    bucket: str,
    key: str,
    data: bytes,
    content_type: str,
) -> None:
    client.put_object(
        Bucket=bucket,
        Key=key,
        Body=data,
        ContentType=content_type,
    )


def read_object(
    client: BaseClient,
    bucket: str,
    key: str,
) -> bytes:
    response = client.get_object(
        Bucket=bucket,
        Key=key,
    )

    with response["Body"] as body:
        return body.read()


def delete_object(
    client: BaseClient,
    bucket: str,
    key: str,
) -> None:
    client.delete_object(
        Bucket=bucket,
        Key=key,
    )