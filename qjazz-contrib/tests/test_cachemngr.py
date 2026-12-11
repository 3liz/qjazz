import contextlib
import os
import shutil

from pathlib import Path

import pytest

from qjazz_cache.errors import ResourceNotAllowed, StrictCheckingFailure
from qjazz_cache.prelude import (
    CacheEntry,
    CacheManager,
    CheckoutStatus,
    ProjectMetadata,
    ProjectsConfig,
    ResourceStore,
)
from qjazz_cache.routes import DynamicRoute, StaticRoute
from qjazz_core import logger


def test_search_paths(config: ProjectsConfig):
    sp = config.search_paths
    for route in sp._routes.values():
        assert isinstance(route, (StaticRoute, DynamicRoute))

        _, url = route.cannonical
        assert url.scheme, "Expecting scheme"


def test_path_resolution(data: Path, config: ProjectsConfig):
    cm = CacheManager(config)

    uri = cm.resolve_path("/tests/project_simple")
    assert uri.scheme == "file", f"Expecting 'file' scheme, found '{uri.scheme}'"
    assert uri.path == f"{data.joinpath('samples/project_simple')}"


def test_collect_projects(data: Path, config: ProjectsConfig):
    cm = CacheManager(config)

    collected = list(cm.collect_projects())
    logger.debug(collected)
    assert len(collected) > 0
    for md, _ in collected:
        match md.scheme:
            case "file":
                path = Path(md.uri)
                assert md.storage == "file"
                assert md.name == path.stem
                assert path.is_relative_to(data)
            case _:
                pytest.fail(reason=f"unexpected scheme: '{md.scheme}'")


def test_collect_projects_from_search_path(config: ProjectsConfig):
    cm = CacheManager(config)

    collected = list(cm.collect_projects("/france"))
    assert len(collected) > 0
    print("\n")
    for md, public_path in collected:
        print("#", md, public_path)
        assert public_path.startswith("/france")


def test_checkout_project(config: ProjectsConfig):
    cm = CacheManager(config)

    url = cm.resolve_path("/france/france_parts.qgs")

    md, status = cm.checkout(url)
    assert status == CheckoutStatus.NEW
    assert isinstance(md, ProjectMetadata)

    entry, _ = cm.update(md, status)
    assert isinstance(entry, CacheEntry)

    md, status = cm.checkout(url)
    assert status == CheckoutStatus.UNCHANGED


def test_update_outdated_project(data: Path, tmp_path: Path):
    """Regression test: updating an outdated project must store
    the last modification time of the reloaded project; otherwise
    the project is reloaded on every subsequent checkout.
    """
    shutil.copytree(data.joinpath("france_parts"), tmp_path.joinpath("france"))

    conf = ProjectsConfig(
        trust_layer_metadata=True,
        search_paths={"/france": f"{tmp_path}/france/"},
    )
    CacheManager.initialize_handlers(conf)
    cm = CacheManager(conf)

    url = cm.resolve_path("/france/france_parts.qgs")

    md, status = cm.checkout(url)
    assert isinstance(md, ProjectMetadata)
    assert status == CheckoutStatus.NEW
    cm.update(md, status)

    # Simulate a project publication
    path = tmp_path.joinpath("france", "france_parts.qgs")
    mtime = path.stat().st_mtime + 10
    os.utime(path, (mtime, mtime))

    entry, status = cm.checkout(url)
    assert status == CheckoutStatus.NEEDUPDATE
    assert isinstance(entry, CacheEntry)

    # Update as done when serving requests
    entry, status = cm.update(entry.md, status)
    assert status == CheckoutStatus.UPDATED
    assert entry.md.last_modified == mtime

    # The project must not be considered outdated anymore
    _, status = cm.checkout(url)
    assert status == CheckoutStatus.UNCHANGED


def test_checkout_invalid_layers(config: ProjectsConfig):
    cm = CacheManager(config)

    url = cm.resolve_path("/tests/project_simple_with_invalid.qgs")

    md, status = cm.checkout(url)
    assert status == CheckoutStatus.NEW
    assert isinstance(md, ProjectMetadata)

    with pytest.raises(StrictCheckingFailure):
        _ = cm.update(md, status)


def test_resource_stream(config: ProjectsConfig):
    cm = CacheManager(config)

    url = cm.resolve_path("/montpellier/montpellier.qgs.png")
    print("\n::test_resource_stream::url", url)

    handler = cm.get_protocol_handler(url.scheme)
    assert isinstance(handler, ResourceStore)

    res = handler.get_resource(url)
    print("::test_resource_stream::res", res)
    assert res is not None
    assert res.size > 0

    with contextlib.closing(res) as res:
        b = res.read(50)
        assert len(b) == 50

    url = cm.resolve_path("/montpellier/i_do_not_exists")
    print("\n::test_resource_stream::url", url)

    handler = cm.get_protocol_handler(url.scheme)
    assert isinstance(handler, ResourceStore)
    assert handler.get_resource(url) is None


def test_invalid_path(config: ProjectsConfig):
    cm = CacheManager(config)

    with pytest.raises(ResourceNotAllowed):
        url = cm.resolve_path("/i_do_not_exists")
        print("\n::test_resource_stream::url", url)


@pytest.fixture
def projects_dir(data: Path, tmp_path: Path) -> Path:
    """Writable copy of the 'france_parts' projects"""
    path = tmp_path.joinpath("france")
    shutil.copytree(data.joinpath("france_parts"), path)
    return path


@pytest.fixture
def local_cm(projects_dir: Path) -> CacheManager:
    """Cache manager working on a writable copy of projects"""
    conf = ProjectsConfig(
        trust_layer_metadata=True,
        search_paths={"/france": f"{projects_dir}/"},
    )
    CacheManager.initialize_handlers(conf)
    return CacheManager(conf)


def _load(cm: CacheManager, path: str) -> CacheEntry:
    md, status = cm.checkout(cm.resolve_path(path))
    assert status == CheckoutStatus.NEW
    entry, _ = cm.update(md, status)  # type: ignore [arg-type]
    return entry


def _touch(path: Path, delta: float) -> float:
    """Shift the modification time of a file"""
    mtime = path.stat().st_mtime + delta
    os.utime(path, (mtime, mtime))
    return mtime


def test_update_cache_with_removed_project(local_cm: CacheManager, projects_dir: Path):
    """Issue 1: update_cache() must not fail when a project has been removed"""
    shutil.copy(
        projects_dir.joinpath("france_parts.qgs"),
        projects_dir.joinpath("france_parts_copy.qgs"),
    )

    _load(local_cm, "/france/france_parts.qgs")
    _load(local_cm, "/france/france_parts_copy.qgs")
    assert len(local_cm) == 2

    projects_dir.joinpath("france_parts_copy.qgs").unlink()

    statuses = {e.md.name: status for e, status in local_cm.update_cache()}
    assert statuses == {
        "france_parts": CheckoutStatus.UNCHANGED,
        "france_parts_copy": CheckoutStatus.REMOVED,
    }
    assert len(local_cm) == 1


def test_failed_reload_drops_cached_project(local_cm: CacheManager, projects_dir: Path):
    """Issue 2 (design choice): a failed reload drops the project
    from the cache; it will be loaded again as a new project.
    """
    _load(local_cm, "/france/france_parts.qgs")

    # Simulate a project being written
    path = projects_dir.joinpath("france_parts.qgs")
    path.write_text("<!DOCTYPE qgis><qgis")
    _touch(path, 10)

    url = local_cm.resolve_path("/france/france_parts.qgs")
    e, status = local_cm.checkout(url)
    assert status == CheckoutStatus.NEEDUPDATE

    with pytest.raises(CacheManager.UnreadableResource):
        local_cm.update(e, status)  # type: ignore [arg-type]

    assert len(local_cm) == 0
    _, status = local_cm.checkout(url)
    assert status == CheckoutStatus.NEW


@pytest.mark.parametrize("caller", ["entry", "metadata", "update_cache"])
def test_reload_keeps_pinned_flag(local_cm: CacheManager, projects_dir: Path, caller: str):
    """Issue 3: reloading a pinned project must keep it pinned,
    whatever the way update() is called
    """
    entry = _load(local_cm, "/france/france_parts.qgs")
    entry.pin()

    _touch(projects_dir.joinpath("france_parts.qgs"), 10)

    url = local_cm.resolve_path("/france/france_parts.qgs")
    e, status = local_cm.checkout(url)
    assert status == CheckoutStatus.NEEDUPDATE
    assert isinstance(e, CacheEntry)

    match caller:
        case "entry":
            e, status = local_cm.update(e, status)
        case "metadata":
            # As done in qjazz_rpc.op_requests
            e, status = local_cm.update(e.md, status)
        case "update_cache":
            [(e, status)] = list(local_cm.update_cache())

    assert status == CheckoutStatus.UPDATED
    assert e is not entry
    assert e.pinned


def test_older_project_needs_update(local_cm: CacheManager, projects_dir: Path):
    """Issue 4: a project replaced by an older version must be reloaded"""
    entry = _load(local_cm, "/france/france_parts.qgs")

    # Restore an older version of the project
    path = projects_dir.joinpath("france_parts.qgs")
    mtime = _touch(path, -3600)

    url = local_cm.resolve_path("/france/france_parts.qgs")
    _, status = local_cm.checkout(url)
    assert status == CheckoutStatus.NEEDUPDATE

    _, status = local_cm.checkout_entry(entry)
    assert status == CheckoutStatus.NEEDUPDATE

    [(e, status)] = list(local_cm.update_cache())
    assert status == CheckoutStatus.UPDATED
    assert e.md.last_modified == mtime


def test_replaced_project_needs_update(local_cm: CacheManager, projects_dir: Path):
    """Issue 4: a project atomically replaced (rename) by a file with
    the same modification time must be reloaded
    """
    entry = _load(local_cm, "/france/france_parts.qgs")

    # Publish with a temporary file and preserved times (i.e `cp -p` + `mv`)
    path = projects_dir.joinpath("france_parts.qgs")
    tmp = projects_dir.joinpath("france_parts.qgs.tmp")
    shutil.copy2(path, tmp)
    tmp.replace(path)

    assert path.stat().st_mtime == entry.md.last_modified

    url = local_cm.resolve_path("/france/france_parts.qgs")
    _, status = local_cm.checkout(url)
    assert status == CheckoutStatus.NEEDUPDATE

    e, status = local_cm.update(entry, status)
    assert status == CheckoutStatus.UPDATED
    assert e.md.etag != entry.md.etag

    _, status = local_cm.checkout(url)
    assert status == CheckoutStatus.UNCHANGED


def test_project_written_in_place_needs_update(local_cm: CacheManager, projects_dir: Path):
    """A project modified in place with a preserved modification time
    must be reloaded
    """
    entry = _load(local_cm, "/france/france_parts.qgs")

    path = projects_dir.joinpath("france_parts.qgs")
    st = path.stat()
    with path.open("a") as f:
        f.write("\n")
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))

    assert path.stat().st_mtime == entry.md.last_modified

    url = local_cm.resolve_path("/france/france_parts.qgs")
    _, status = local_cm.checkout(url)
    assert status == CheckoutStatus.NEEDUPDATE
