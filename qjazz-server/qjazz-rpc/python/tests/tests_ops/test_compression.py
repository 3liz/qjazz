import gzip
import json
import zlib

from qjazz_core.qgis import Server

from qjazz_cache.prelude import CacheManager
from qjazz_rpc import messages, op_requests
from qjazz_rpc.compression import (
    CompressionConfig,
    Encoding,
    negotiate,
    negotiate_from_headers,
)
from qjazz_rpc.config import QgisConfig
from qjazz_rpc.requests import Response
from qjazz_rpc.worker import Feedback

from .connection import Connection


def test_compression_negotiate():
    assert negotiate(None) is None
    assert negotiate("") is None
    assert negotiate("identity") is None
    assert negotiate("br") is None
    assert negotiate("gzip") == Encoding.GZIP
    assert negotiate("deflate") == Encoding.DEFLATE
    assert negotiate("GZip") == Encoding.GZIP
    # gzip preferred over deflate
    assert negotiate("deflate, gzip, br") == Encoding.GZIP
    # Quality values
    assert negotiate("gzip;q=0.5, deflate") == Encoding.DEFLATE
    assert negotiate("gzip;q=0, deflate;q=0") is None
    assert negotiate("gzip; q=0.8, deflate ;q=0.9") == Encoding.DEFLATE
    # Wildcard
    assert negotiate("*") == Encoding.GZIP
    assert negotiate("gzip;q=0, *") == Encoding.DEFLATE
    # Invalid quality value
    assert negotiate("gzip;q=foo, deflate") == Encoding.DEFLATE

    assert negotiate_from_headers([("Accept-Encoding", "gzip")]) == Encoding.GZIP
    assert negotiate_from_headers([("accept-encoding", "deflate")]) == Encoding.DEFLATE
    assert negotiate_from_headers([("x-qgis-foo", "gzip")]) is None


def test_compression_mime_types():
    conf = CompressionConfig()
    assert conf.is_compressible("application/json")
    assert conf.is_compressible("application/vnd.geo+json; charset=utf-8")
    assert conf.is_compressible("text/xml; subtype=gml/3.1.1")
    assert conf.is_compressible("application/vnd.ogc.wms_xml")
    assert conf.is_compressible("application/vnd.ogc.se_xml")
    assert conf.is_compressible("TEXT/HTML")
    assert not conf.is_compressible("image/png")
    assert not conf.is_compressible("image/jpeg")
    assert not conf.is_compressible(None)
    assert not conf.is_compressible("")


#
# Response
#

BODY = json.dumps({"type": "FeatureCollection", "features": [{"id": i} for i in range(1000)]}).encode()


def send(
    conn: Connection,
    parts: list[bytes],
    *,
    content_type: str = "application/json",
    encoding: Encoding | None = Encoding.GZIP,
    headers: dict[str, str] | None = None,
    config: CompressionConfig | None = None,
) -> tuple[dict[str, str], bytes]:
    resp = Response(
        conn,
        content_encoding=encoding,
        compression=config or CompressionConfig(),
    )
    resp.setHeader("Content-Type", content_type)
    for k, v in (headers or {}).items():
        resp.setHeader(k, v)

    # Each part except the last is flushed
    for part in parts[:-1]:
        resp.io().write(part)
        resp.flush()
    resp.io().write(parts[-1])
    resp.finish()

    status, reply = conn.read_message()
    assert status == 200
    reply = messages.RequestReply.model_validate(reply)
    body = b"".join(conn.stream_bytes())
    return {k.lower(): v for k, v in reply.headers}, body


def test_compression_response(qgis_server: Server):
    headers, body = send(Connection(), [BODY])

    assert headers["content-encoding"] == "gzip"
    assert headers["vary"] == "Accept-Encoding"
    assert int(headers["content-length"]) == len(body)
    assert len(body) < len(BODY)
    assert gzip.decompress(body) == BODY


def test_compression_response_deflate(qgis_server: Server):
    headers, body = send(Connection(), [BODY], encoding=Encoding.DEFLATE)

    assert headers["content-encoding"] == "deflate"
    assert zlib.decompress(body) == BODY


def test_compression_response_streamed(qgis_server: Server):
    parts = [BODY[i : i + 4096] for i in range(0, len(BODY), 4096)]
    assert len(parts) > 2

    headers, body = send(Connection(), parts)

    assert headers["content-encoding"] == "gzip"
    # Length is unknown when the headers are sent
    assert "content-length" not in headers
    assert gzip.decompress(body) == BODY


def test_compression_response_not_accepted(qgis_server: Server):
    headers, body = send(Connection(), [BODY], encoding=None)

    assert "content-encoding" not in headers
    assert int(headers["content-length"]) == len(BODY)
    assert body == BODY


def test_compression_response_not_compressible(qgis_server: Server):
    headers, body = send(Connection(), [BODY], content_type="image/png")

    assert "content-encoding" not in headers
    assert body == BODY


def test_compression_response_small(qgis_server: Server):
    headers, body = send(Connection(), [b'{"type": "FeatureCollection"}'])

    assert "content-encoding" not in headers
    assert body == b'{"type": "FeatureCollection"}'


def test_compression_response_already_encoded(qgis_server: Server):
    data = gzip.compress(BODY)
    headers, body = send(Connection(), [data], headers={"Content-Encoding": "gzip"})

    # Not compressed twice
    assert headers["content-encoding"] == "gzip"
    assert "vary" not in headers
    assert body == data


def test_compression_response_vary(qgis_server: Server):
    headers, body = send(Connection(), [BODY], headers={"Vary": "Origin"})

    assert headers["vary"] == "Origin, Accept-Encoding"
    assert gzip.decompress(body) == BODY


#
# Request
#


def request_features(
    qgis_server: Server,
    feedback: Feedback,
    qgis_config: QgisConfig,
    headers: list[tuple[str, str]],
) -> tuple[dict[str, str], bytes]:
    cm = CacheManager.get_service()

    conn = Connection()

    op_requests.handle_ows_request(
        conn,
        messages.OwsRequestMsg(
            service="WFS",
            request="GetFeature",
            version="1.0.0",
            options="SERVICE=WFS&REQUEST=GetFeature&TYPENAME=france_parts_bordure&OUTPUTFORMAT=geojson",
            target="/france/france_parts",
            url="http://localhost:8080/test.3liz.com",
            request_id="test_compression_request",
            headers=headers,
        ),
        qgis_server,
        cm,
        qgis_config,
        cache_id="test",
        feedback=feedback.feedback,
    )

    status, resp = conn.read_message()
    assert status == 200

    resp = messages.RequestReply.model_validate(resp)
    assert resp.status_code == 200

    body = b"".join(conn.stream_bytes())
    return {k.lower(): v for k, v in resp.headers}, body


def test_compression_request(qgis_server: Server, feedback: Feedback, qgis_config: QgisConfig):
    headers, body = request_features(
        qgis_server,
        feedback,
        qgis_config,
        [("accept-encoding", "gzip, deflate, br")],
    )

    assert headers["content-encoding"] == "gzip"

    data = gzip.decompress(body)
    assert len(body) < len(data)
    _ = json.loads(data.decode())

    # Not compressed without Accept-Encoding
    headers, plain = request_features(qgis_server, feedback, qgis_config, [])
    assert "content-encoding" not in headers
    assert plain == data
