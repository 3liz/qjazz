"""Qgis server request handler"""

import traceback

from time import time
from typing import Optional

from qjazz_core import logger

from qgis.core import QgsFeedback
from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice
from qgis.server import QgsServerRequest, QgsServerResponse

from . import messages as _m
from .compression import CompressionConfig, Encoder, Encoding


def _to_qgis_method(method: _m.HTTPMethod) -> QgsServerRequest.Method:
    match method:
        case _m.HTTPMethod.GET:
            return QgsServerRequest.Method.GetMethod
        case _m.HTTPMethod.HEAD:
            return QgsServerRequest.Method.HeadMethod
        case _m.HTTPMethod.POST:
            return QgsServerRequest.Method.PostMethod
        case _m.HTTPMethod.PUT:
            return QgsServerRequest.Method.PutMethod
        case _m.HTTPMethod.DELETE:
            return QgsServerRequest.Method.DeleteMethod
        case _m.HTTPMethod.PATCH:
            return QgsServerRequest.Method.PatchMethod
        case _:
            # Other methods are not implemented
            # in QgisServerRequest
            raise ValueError(method.name)


class Request(QgsServerRequest):
    def __init__(
        self,
        url: str,
        method: QgsServerRequest.Method,
        headers: dict[str | None, str | None],
        data: Optional[bytes],
    ):
        self._data = data
        super().__init__(url, method, headers=headers)

    def data(self) -> QByteArray:
        """Override"""
        # Make sure that data is valid
        return QByteArray(self._data) if self._data else QByteArray()


# Define default chunk size to be 1Mo
DEFAULT_CHUNK_SIZE = 1024 * 1024

OpenReadWriteFlag = QIODevice.OpenModeFlag.ReadWrite


class Response(QgsServerResponse):
    """Adaptor to handler response

    The data is written at 'flush()' call.
    """

    def __init__(
        self,
        conn: _m.Connection,
        *,
        target: Optional[str] = None,
        co_status: Optional[int] = None,
        headers: Optional[dict] = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        cache_id: str = "",
        feedback: Optional[QgsFeedback] = None,
        header_prefix: Optional[str] = None,
        content_encoding: Optional[Encoding] = None,
        compression: Optional[CompressionConfig] = None,
    ):
        super().__init__()
        self._buffer = QBuffer()
        self._buffer.open(OpenReadWriteFlag)
        self._finish = False
        self._conn = conn
        self._status_code = 200
        self._header_written = False
        self._headers: dict[str, str] = {}
        self._co_status = co_status
        self._timestamp = time()
        self._extra_headers: dict[str, str] = headers or {}
        self._chunk_size = chunk_size
        self._cache_id = cache_id
        self._feedback = feedback
        self._header_prefix = header_prefix or ""
        self._target = target
        # Encoding accepted by the client
        self._content_encoding = content_encoding
        self._compression = compression
        self._encoder: Optional[Encoder] = None

    # Since 3.36
    def feedback(self) -> Optional[QgsFeedback]:
        return self._feedback

    def setStatusCode(self, code: int) -> None:
        if not self._header_written:
            self._status_code = code
        else:
            logger.error("Cannot set status code after header written")

    def statusCode(self) -> int:
        return self._status_code

    def finish(self) -> None:
        """Terminate the request"""
        if not self._finish:
            self._finish = True
            self.flush()

    def _send_response(self):
        """Send response"""
        self._headers.update(self._extra_headers)

        # Return reply
        _m.send_reply(
            self._conn,
            _m.RequestReply(
                target=self._target,
                status_code=self._status_code,
                headers=[(f"{self._header_prefix}{k}", v) for k, v in self._headers.items()],
                checkout_status=self._co_status,
                cache_id=self._cache_id,
            ),
        )
        self._header_written = True

    def _find_header(self, key: str) -> Optional[str]:
        """Case insensitive header lookup

        Return the actual header key
        """
        key = key.lower()
        return next((k for k in self._headers if k.lower() == key), None)

    def _setup_encoder(self, size: int) -> None:
        """Set up compression before headers are written"""
        if self._content_encoding is None or self._compression is None:
            return
        # No body
        if self._status_code < 200 or self._status_code in (204, 304):
            return
        # Already encoded (i.e by a plugin)
        if self._find_header("Content-Encoding"):
            return
        content_type = self._find_header("Content-Type")
        if not self._compression.is_compressible(
            self._headers[content_type] if content_type else None,
        ):
            return
        # Small responses sent at once
        if self._finish and size < self._compression.min_size:
            return

        self._encoder = Encoder(self._content_encoding, self._compression.level)

        content_length = self._find_header("Content-Length")
        if content_length:
            del self._headers[content_length]
        self._headers["Content-Encoding"] = self._content_encoding.value

        vary = self._find_header("Vary")
        if vary:
            self._headers[vary] = f"{self._headers[vary]}, Accept-Encoding"
        else:
            self._headers["Vary"] = "Accept-Encoding"

    def flush(self) -> None:
        """Write the data to the queue
        and flush the socket

        Headers will be written at the first call to flush()
        """
        self._buffer.seek(0)
        bytes_avail = self._buffer.bytesAvailable()

        # Note: QBytarray implement the Buffer protocol
        data = memoryview(self._buffer.buffer())[:bytes_avail]  # type: ignore [arg-type]

        if not self._header_written:
            self._setup_encoder(bytes_avail)

        if self._encoder:
            data = memoryview(self._encoder.compress(data, finish=self._finish))
            bytes_avail = len(data)

        if self._finish and bytes_avail and not self._header_written:
            # Make sure that we have Content-length set
            self._headers["Content-Length"] = f"{bytes_avail}"

        if not self._header_written:
            # Send response
            self._send_response()

        # Send data as chunks
        MAX_CHUNK_SIZE = self._chunk_size
        chunks = (data[i : i + MAX_CHUNK_SIZE] for i in range(0, bytes_avail, MAX_CHUNK_SIZE))
        for chunk in chunks:
            logger.trace("Sending chunk of %s bytes", len(chunk))
            _m.send_chunk(self._conn, chunk)

        if self._finish:
            # Send sentinel to signal end of data
            logger.trace("Sending final chunk")
            _m.send_chunk(self._conn, b"")

        self._buffer.buffer().clear()
        self._buffer.reset()

    def header(self, key: str) -> str:  # type: ignore [override]
        return self._headers.get(key) or ""

    def headers(self) -> dict[str, str]:
        return self._headers

    def io(self) -> QIODevice:
        return self._buffer

    def data(self) -> QByteArray:
        return self._buffer.data()

    def setHeader(self, key: str, value: str) -> None:  # type: ignore [override]
        if not self._header_written:
            self._headers[key] = value
        else:
            logger.error("Cannot set header after header written")

    def removeHeader(self, key: str) -> None:  # type: ignore [override]
        self._headers.pop(key, None)

    def sendError(self, code: int, message: Optional[str] = None) -> None:
        try:
            if not self._header_written:
                logger.error("Qgis server error: %s (%s)", message, code)
                self._status_code = code
                self.truncate()
                self._buffer.write(message.encode() if message else b"")
                self.finish()
            else:
                logger.error("Cannot set error after header written")
        except Exception:
            logger.critical("Unrecoverable exception:\n%s", traceback.format_exc())

    def clear(self) -> None:
        self._headers = {}
        self.truncate()

    def headersSent(self) -> bool:
        return self._header_written

    def truncate(self) -> None:
        """Truncate buffer"""
        self._buffer.seek(0)
        self._buffer.buffer().clear()
