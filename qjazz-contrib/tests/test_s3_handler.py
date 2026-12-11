"""S3 protocol handler tests

These tests do not require a running S3 service:
the Minio client is replaced by a fake one.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from minio import S3Error

from qjazz_cache.handlers.s3 import S3HandlerConfig, S3ProtocolHandler


class FakeMinio:
    def __init__(self, objects: dict[tuple[str, str], tuple[datetime, str]]):
        self.objects = objects

    def stat_object(self, bucket_name: str, object_name: str) -> SimpleNamespace:
        if (bucket_name, object_name) not in self.objects:
            raise S3Error(
                "NoSuchKey",
                "The specified key does not exist",
                object_name,
                None,
                None,
                None,  # type: ignore [arg-type]
                bucket_name=bucket_name,
                object_name=object_name,
            )
        last_modified, etag = self.objects[(bucket_name, object_name)]
        return SimpleNamespace(last_modified=last_modified, etag=etag)


@pytest.fixture
def handler() -> S3ProtocolHandler:
    h = S3ProtocolHandler(
        S3HandlerConfig(
            endpoint="localhost:9000",
            access_key="qjazz",
            secret_key="qjazz",  # noqa S106
            secure=False,
        ),
    )
    h._client = FakeMinio(  # type: ignore [assignment]
        {("bucket", "/project.qgz"): (datetime.now(timezone.utc), "etag-1")},
    )
    return h


@pytest.mark.parametrize("target", ["s3://bucket/project", "s3://bucket/project.qgz"])
def test_s3_cache_key(handler: S3ProtocolHandler, target: str):
    """Issue 5: the cache key must not depend on the project suffix
    nor on the existence of the project
    """
    url = urlsplit(target)
    key = handler.resolve_uri(url)
    assert key == "s3://bucket/project"

    md = handler.project_metadata(url)
    assert md.uri == "s3://bucket/project.qgz"
    assert md.name == "project"

    # resolve_uri() is idempotent with the metadata uri
    assert handler.resolve_uri(urlsplit(md.uri)) == key

    # Remove the project
    handler._client.objects.clear()  # type: ignore [attr-defined]

    with pytest.raises(FileNotFoundError):
        handler.project_metadata(url)

    assert handler.resolve_uri(url) == key


@pytest.mark.parametrize(
    "rooturl,uri",
    [
        ("s3://bucket/prefix", "s3://bucket/prefix/project.qgz"),
        ("s3://bucket/prefix/", "s3://bucket/prefix/project.qgz"),
        ("s3://bucket", "s3://bucket/project.qgz"),
        ("s3://bucket/", "s3://bucket/project.qgz"),
    ],
)
def test_s3_public_path(handler: S3ProtocolHandler, rooturl: str, uri: str):
    """Issue 6: public_path() must return the path relative to the location"""
    assert handler.public_path(uri, "/loc", urlsplit(rooturl)) == "/loc/project.qgz"


def test_s3_etag(handler: S3ProtocolHandler):
    """A new upload within the same second must be detected"""
    url = urlsplit("s3://bucket/project")

    md = handler.project_metadata(url)
    assert md.etag == "etag-1"

    # New upload, same modification time (S3 has a 1s resolution)
    objects = handler._client.objects  # type: ignore [attr-defined]
    last_modified, _ = objects[("bucket", "/project.qgz")]
    objects[("bucket", "/project.qgz")] = (last_modified, "etag-2")

    new_md = handler.project_metadata(url)
    assert new_md.last_modified == md.last_modified
    assert new_md.has_changed(md)
