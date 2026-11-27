from io import BytesIO
from unittest.mock import MagicMock
from storage.s3 import delete_object, read_object, upload_object


def test_upload_object_sends_expected_values_to_client():
    client = MagicMock()

    upload_object(
        client=client,
        bucket="portfolio-images",
        key="example_text",
        data=b"hello_world",
        content_type="text/plain",
    )

    client.put_object.assert_called_once_with(
        Bucket="portfolio-images",
        Key="example_text",
        Body=b"hello_world",
        ContentType="text/plain",
    )

def test_read_object_returns_bytes_and_closes_body():
    client = MagicMock()
    body = BytesIO(b"hello_world")
    client.get_object.return_value = {"Body": body}

    result = read_object(
        client=client,
        bucket="portfolio-images",
        key="example_text",
    )

    client.get_object.assert_called_once_with(
        Bucket="portfolio-images",
        Key="example_text",
    )
    assert result == b"hello_world"
    assert body.closed

def test_delete_object_sends_expected_values_to_client():
    client = MagicMock()

    delete_object(
        client=client,
        bucket="portfolio-images",
        key="example_text",
    )

    client.delete_object.assert_called_once_with(
        Bucket="portfolio-images",
        Key="example_text",
    )

    