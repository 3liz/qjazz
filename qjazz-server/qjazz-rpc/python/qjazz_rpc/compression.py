#
# HTTP response compression
#
import zlib

from enum import Enum
from fnmatch import fnmatchcase
from typing import Iterable, Optional

from qjazz_core import config
from qjazz_core.models import Field


class Encoding(Enum):
    GZIP = "gzip"
    DEFLATE = "deflate"

    @property
    def wbits(self) -> int:
        match self:
            # gzip header and trailer
            case Encoding.GZIP:
                return 16 + zlib.MAX_WBITS
            # HTTP 'deflate' is zlib wrapped deflate (RFC 9110)
            case Encoding.DEFLATE:
                return zlib.MAX_WBITS


DEFAULT_MIME_TYPES = [
    "text/*",
    "application/json",
    "application/*+json",
    "application/xml",
    "application/*+xml",
    "application/javascript",
    "application/x-javascript",
    # OGC XML/GML formats (i.e 'application/vnd.ogc.wms_xml')
    "application/vnd.ogc.*",
]


class CompressionConfig(config.ConfigBase):
    enabled: bool = Field(
        default=False,
        title="Enable response compression",
        description="""
        Compress responses according to the 'Accept-Encoding'
        request header. Supported encodings are 'gzip' and 'deflate'.
        Note that the 'Accept-Encoding' header must be forwarded
        to the backend.
        """,
    )
    level: int = Field(
        default=6,
        ge=1,
        le=9,
        title="Compression level",
        description="Compression level from 1 (fastest) to 9 (best compression).",
    )
    min_size: int = Field(
        default=1024,
        ge=0,
        title="Minimum size",
        description="""
        Minimum size in bytes of a response for being compressed.
        Note that this applies only to responses sent at once:
        streamed responses are always compressed.
        """,
    )
    mime_types: list[str] = Field(
        default=DEFAULT_MIME_TYPES,
        title="Compressible content types",
        description="""
        Content types of responses that will be compressed.
        Wildcards are supported (i.e 'text/*', 'application/*+json').
        """,
    )

    def is_compressible(self, content_type: Optional[str]) -> bool:
        if not content_type:
            return False
        mime = content_type.split(";", 1)[0].strip().lower()
        return any(fnmatchcase(mime, pattern.lower()) for pattern in self.mime_types)


def negotiate(accept_encoding: Optional[str]) -> Optional[Encoding]:
    """Select the encoding from the 'Accept-Encoding' header value

    Return None if no supported encoding is accepted.
    'gzip' is preferred over 'deflate' for equal quality values.
    """
    if not accept_encoding:
        return None

    qvalues: dict[str, float] = {}
    for item in accept_encoding.split(","):
        coding, _, params = item.strip().partition(";")
        coding = coding.strip().lower()
        if not coding:
            continue
        q = 1.0
        for param in params.split(";"):
            name, _, value = param.strip().partition("=")
            if name.strip().lower() == "q":
                try:
                    q = float(value)
                except ValueError:
                    q = 0.0
        qvalues[coding] = q

    wildcard = qvalues.get("*")

    best: Optional[tuple[float, Encoding]] = None
    for encoding in (Encoding.GZIP, Encoding.DEFLATE):
        quality = qvalues.get(encoding.value, wildcard)
        if quality is not None and quality > 0 and (best is None or quality > best[0]):
            best = (quality, encoding)

    return best[1] if best else None


def negotiate_from_headers(headers: Iterable[tuple[str, str]]) -> Optional[Encoding]:
    """Select the encoding from request headers"""
    return negotiate(
        ",".join(v for k, v in headers if k.lower() == "accept-encoding"),
    )


class Encoder:
    """Incremental compressor"""

    def __init__(self, encoding: Encoding, level: int):
        self.encoding = encoding
        self._compressor = zlib.compressobj(level, zlib.DEFLATED, encoding.wbits)

    def compress(self, data: bytes | memoryview, *, finish: bool) -> bytes:
        """Compress data

        Data is flushed when `finish` is true and the encoder
        cannot be used afterward.
        """
        out = self._compressor.compress(data)
        if finish:
            out += self._compressor.flush(zlib.Z_FINISH)
        return out
