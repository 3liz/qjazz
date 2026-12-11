import contextlib
import os
import shutil
import zipfile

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
from qjazz_cache.routes import DynamicRoute, StaticRoute, validate_url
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


TARGETS = ("/france/france_parts", "/france/france_parts.qgs", "/france/france_parts.qgz")


def test_project_name_resolution(local_cm: CacheManager):
    """Issue 5: the project suffix is ignored; all forms of the
    target share the same cache key and the same entry
    """
    handler = local_cm.get_protocol_handler("file")

    keys = {handler.resolve_uri(local_cm.resolve_path(t)) for t in TARGETS}
    assert len(keys) == 1

    entry = _load(local_cm, TARGETS[0])
    assert entry.md.uri.endswith("france_parts.qgs")

    # resolve_uri() is idempotent with the metadata uri
    assert handler.resolve_uri(validate_url(entry.md.uri)) in keys

    for target in TARGETS:
        e, status = local_cm.checkout(local_cm.resolve_path(target))
        assert status == CheckoutStatus.UNCHANGED
        assert e is entry

    assert len(local_cm) == 1


@pytest.mark.parametrize("loaded_as", TARGETS)
@pytest.mark.parametrize("requested_as", TARGETS)
def test_removed_project(
    local_cm: CacheManager,
    projects_dir: Path,
    loaded_as: str,
    requested_as: str,
):
    """Issue 5: a removed project must be detected whatever
    the form of the target used for loading and requesting it
    """
    entry = _load(local_cm, loaded_as)

    projects_dir.joinpath("france_parts.qgs").unlink()

    e, status = local_cm.checkout(local_cm.resolve_path(requested_as))
    assert status == CheckoutStatus.REMOVED
    assert e is entry

    local_cm.update(e, status)  # type: ignore [arg-type]
    assert len(local_cm) == 0


def _replace_qgs_by_qgz(projects_dir: Path):
    """Replace the .qgs project by a .qgz project"""
    qgs = projects_dir.joinpath("france_parts.qgs")
    with zipfile.ZipFile(projects_dir.joinpath("france_parts.qgz"), "w") as z:
        z.write(qgs, qgs.name)
    qgs.unlink()


@pytest.mark.parametrize("caller", ["checkout", "update_cache"])
def test_project_replaced_by_qgz(local_cm: CacheManager, projects_dir: Path, caller: str):
    """A cached .qgs project replaced by a .qgz project must be reloaded
    from the .qgz file and keep its pinned state
    """
    entry = _load(local_cm, "/france/france_parts")
    assert entry.md.uri.endswith(".qgs")
    entry.pin()

    _replace_qgs_by_qgz(projects_dir)

    url = local_cm.resolve_path("/france/france_parts")

    match caller:
        case "checkout":
            e, status = local_cm.checkout(url)
            assert status == CheckoutStatus.NEEDUPDATE
            e, status = local_cm.update(e, status)  # type: ignore [arg-type]
        case "update_cache":
            [(e, status)] = list(local_cm.update_cache())

    assert status == CheckoutStatus.UPDATED
    assert e.md.uri.endswith(".qgz")
    assert e.pinned
    assert len(local_cm) == 1

    e2, status = local_cm.checkout(url)
    assert status == CheckoutStatus.UNCHANGED
    assert e2 is e
