#
# Qgis server request operations
#
import os

from string import capwords
from typing import Optional, assert_never, cast
from urllib.parse import parse_qs, urlunsplit

from qjazz_core import logger
from qjazz_core.condition import assert_precondition
from qjazz_core.qgis import Server
from qjazz_core.utils import to_rfc822

from qgis.core import QgsFeedback, QgsProject
from qgis.server import QgsServerRequest

from qjazz_cache.prelude import CacheEntry, CacheManager, CheckoutStatus, ProjectMetadata

from . import messages as _m
from .compression import negotiate_from_headers
from .config import QgisConfig
from .delegate import ROOT_DELEGATE
from .monitor import Monitor
from .op_cache import evict_project_from_cache
from .op_map import InvalidMapRequest, prepare_map_request
from .requests import Request, Response, _to_qgis_method

Co = CheckoutStatus


#
# Server Request
#


def handle_ows_request(
    conn: _m.Connection,
    msg: _m.OwsRequestMsg,
    server: Server,
    cm: CacheManager,
    config: QgisConfig,
    *,
    cache_id: str = "",
    feedback: QgsFeedback,
):
    """Handle OWS request"""

    target = msg.target
    if not target:
        target = os.getenv("QGIS_PROJECT_FILE", "")
        # OWS require a project file
        if not target:
            _m.send_reply(conn, "Missing project", 400)
            return

    log = Monitor(conn if msg.send_report else None)

    entry, co_status = get_project(
        conn,
        cm,
        config,
        target,
        allow_direct=msg.direct,
    )

    # No project found
    # 404 return code set in get_project -> request_project_from_cache
    if not entry:
        return

    resp_hdrs: dict[str, str] | None = None

    options = msg.options
    service = msg.service
    request = msg.request

    if request == "qjazz-request-map":
        service = "WMS"
        request = "GetMap"
        try:
            assert_precondition(options is not None)
            map_req = prepare_map_request(entry.project, cast("str", options))
            method = QgsServerRequest.Method.GetMethod
        except InvalidMapRequest as err:
            _m.send_reply(conn, f"Invalid request: {err}", 400)
            return

        options = map_req.options
        resp_hdrs = map_req.headers

    elif msg.method:
        try:
            method = _to_qgis_method(msg.method)
        except ValueError:
            _m.send_reply(conn, "HTTP Method not supported", 405)
            return
    else:
        method = QgsServerRequest.Method.GetMethod

    if options:
        options = options.removeprefix("?")
        # Rebuild URL for Qgis server
        params = frozenset(k.upper() for k in parse_qs(options))
        if "SERVICE" not in params:
            options = f"SERVICE={service or 'WMS'}&{options}"
        if "REQUEST" not in params and request:
            options = f"REQUEST={request}&{options}"
        if "VERSION" not in params and msg.version:
            options = f"VERSION={msg.version}&{options}"
        url = f"{msg.url or ''}?{options}"
    else:
        url = f"{msg.url or ''}?SERVICE={service or 'WMS'}&REQUEST={request}"
        if msg.version:
            url += f"&VERSION={msg.version}"

    if msg.request_id:
        log.accept(msg.request_id, entry.md.uri)

    (req, resp, project) = handle_generic_request(
        url,
        entry,
        co_status,
        msg.body,
        method,
        msg.headers,
        conn,
        config,
        target=target,
        cache_id=cache_id,
        feedback=feedback,
        header_prefix=msg.header_prefix,
        content_type=msg.content_type,
        resp_hdrs=resp_hdrs,
    )

    server.handle_request(req, resp, project=project)

    log.log(
        msg.request_id or "-",
        service or "<UNKN>",
        request or "<UNKN>",
        target,
        resp,
        entry.hits,
    )


def handle_api_request(
    conn: _m.Connection,
    msg: _m.ApiRequestMsg,
    server: Server,
    cm: CacheManager,
    config: QgisConfig,
    *,
    cache_id: str = "",
    feedback: QgsFeedback,
):
    """Handle api request"""
    target = msg.target
    if not target:
        target = os.getenv("QGIS_PROJECT_FILE", "")

    log = Monitor(conn if msg.send_report else None)

    if target:
        entry, co_status = get_project(
            conn,
            cm,
            config,
            target,
            allow_direct=msg.direct,
        )
        if not entry:
            return
    else:
        entry, co_status = (None, None)

    try:
        method = _to_qgis_method(msg.method)
    except ValueError:
        _m.send_reply(conn, "HTTP Method not supported", 405)
        return

    assert_precondition(msg.headers is not None, "Headers are None")
    headers = msg.headers

    # Rebuild URL for Qgis server
    if msg.delegate:
        # Delegate URL
        url = f"{msg.url.removesuffix('/')}{ROOT_DELEGATE}/{msg.path.removeprefix('/')}"
        # Pass api name as header
        # to api delegate
        headers.append(("x-qgis-api", msg.name))
        api_name = "API Delegate"
    else:
        url = msg.url
        if msg.path:
            url = f"{url.removesuffix('/')}/{msg.path.removeprefix('/')}"
        else:
            url = f"{url}/"
        api_name = config.api_aliases.get(msg.name.upper(), msg.name)

    if msg.options:
        url += f"?{msg.options}"

    if msg.request_id:
        log.accept(msg.request_id, entry.md.uri if entry else None)

    (req, resp, project) = handle_generic_request(
        url,
        entry,
        co_status,
        msg.data,
        method,
        msg.headers,
        conn,
        config,
        target=target,
        cache_id=cache_id,
        feedback=feedback,
        header_prefix=msg.header_prefix,
        content_type=msg.content_type,
    )

    server.handle_request(req, resp, project=project, api=api_name)

    log.log(
        msg.request_id or "-",
        msg.name,
        "OAPI",
        target,
        resp,
        entry.hits if entry else 0,
    )


def handle_generic_request(
    url: str,
    entry: Optional[CacheEntry],
    co_status: Optional[Co],
    data: Optional[bytes],
    method: QgsServerRequest.Method,
    headers: list[tuple[str, str]],
    conn: _m.Connection,
    config: QgisConfig,
    *,
    target: Optional[str],
    cache_id: str,
    feedback: QgsFeedback,
    header_prefix: Optional[str],
    content_type: Optional[str],
    resp_hdrs: Optional[dict[str, str]] = None,
) -> tuple[Request, Response, Optional[QgsProject]]:
    """Handle generic Qgis request"""
    # Response compression
    content_encoding = (
        negotiate_from_headers(headers)
        if config.compression.enabled and method != QgsServerRequest.Method.HeadMethod
        else None
    )

    if entry:
        assert_precondition(co_status is not None)
        project = entry.project
        resp_hdrs = resp_hdrs or {}
        resp_hdrs.update(
            (
                ("x-qgis-last-modified", to_rfc822(entry.md.last_modified)),
                ("x-qgis-cache", "MISS" if cast("Co", co_status) in (Co.NEW, Co.UPDATED) else "HIT"),
            )
        )

        response = Response(
            conn,
            target=target,
            co_status=cast("Co", co_status).value,
            headers=resp_hdrs,
            chunk_size=config.max_chunk_size,
            cache_id=cache_id,
            feedback=feedback,
            header_prefix=header_prefix,
            content_encoding=content_encoding,
            compression=config.compression,
        )
    else:
        project = None
        response = Response(
            conn,
            cache_id=cache_id,
            chunk_size=config.max_chunk_size,
            feedback=feedback,
            header_prefix=header_prefix,
            content_encoding=content_encoding,
            compression=config.compression,
        )

    # XXX QGIS does not complies to standard and handle X-Qgis-* headers
    # in case sensitive way
    req_hdrs = {capwords(k, sep="-"): v for k, v in headers}
    if content_type:
        req_hdrs["Content-Type"] = content_type

    logger.debug("Handling QGIS request: %s", url)

    request = Request(url, method, req_hdrs, data=data)  # type: ignore
    return (request, response, project)


def get_project(
    conn: _m.Connection,
    cm: CacheManager,
    config: QgisConfig,
    target: str,
    allow_direct: bool,
) -> tuple[Optional[CacheEntry], Co]:
    # XXX Prevent error in cache manager
    if not target.startswith("/"):
        target = f"/{target}"

    co_status, entry = request_project_from_cache(
        conn,
        cm,
        config,
        target=target,
        allow_direct=allow_direct,
    )

    if not entry or co_status == Co.REMOVED:
        return (None, co_status)

    entry.hit_me()

    return (entry, co_status)


def request_project_from_cache(
    conn: _m.Connection,
    cm: CacheManager,
    config: QgisConfig,
    target: str,
    allow_direct: bool,
) -> tuple[CheckoutStatus, Optional[CacheEntry]]:
    """Handle project retrieval from cache"""
    try:
        entry: Optional[CacheEntry] = None
        url = cm.resolve_path(target, allow_direct)
        md, co_status = cm.checkout(url)
        match co_status:
            case Co.NEEDUPDATE:
                # This is configuration dependent
                # Projects are updated on request only
                # if the configuration allow it
                # This is not a good idea to keep an outdated
                # project in cache since the associated resources
                # may have changed. But in the other hand it could
                # prevents access while project's ressource are
                # not fully updated
                entry = cast("CacheEntry", md)
                if config.reload_outdated_project_on_request:
                    entry, co_status = cm.update(entry.md, co_status)
            # checkout() never return UPDATED but for
            # the sake of exhaustiveness
            case Co.UNCHANGED | Co.UPDATED:
                entry = cast("CacheEntry", md)
            case Co.NEW:
                if config.load_project_on_request:
                    if config.max_projects <= len(cm) and not evict_project_from_cache(cm):
                        logger.error(
                            "Cannot add NEW project '%s': Maximum projects reached",
                            target,
                        )
                        _m.send_reply(conn, "Max object reached on server", 409)
                    else:
                        entry, co_status = cm.update(cast("ProjectMetadata", md), co_status)
                else:
                    logger.error("load_project_on_request disabled for '%s'", md.uri)  # type: ignore
                    _m.send_reply(conn, f"Resource not found: {target}", 404)
            case Co.REMOVED:
                # Do not serve a removed project
                # Since layer's data may not exists
                # anymore
                entry = cast("CacheEntry", md)
                logger.warning("Requested removed project: %s", entry.md.uri)  # type: ignore
                _m.send_reply(conn, target, 410)
            case Co.NOTFOUND:
                logger.error("Requested project not found: %s", urlunsplit(url))
                _m.send_reply(conn, f"Resource not found: {target}", 404)
            case _ as unreachable:
                assert_never(unreachable)
    # Note: on error, 'entry' must be reset since it may hold
    # an entry that has been removed from the cache.
    except CacheManager.ResourceNotAllowed as err:
        _m.send_reply(conn, str(err), 403)
        co_status, entry = Co.NOTFOUND, None
    except CacheManager.StrictCheckingFailure as err:
        logger.critical("Strict checking error: %s", err)
        _m.send_reply(conn, str(err), 500)
        co_status, entry = Co.NOTFOUND, None
    except CacheManager.UnreadableResource as err:
        # The project may be in the process of being written:
        # let the client retry later
        logger.error("Unreadable project: %s", err)
        _m.send_reply(conn, f"Project not available: {target}", 503)
        co_status, entry = Co.NOTFOUND, None

    return co_status, entry
