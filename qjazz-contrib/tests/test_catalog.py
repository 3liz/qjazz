import shutil

from pathlib import Path

import pytest

from qjazz_cache.prelude import CacheManager, CheckoutStatus, ProjectsConfig
from qjazz_ogc.catalog import Catalog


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


@pytest.mark.parametrize("cached", [False, True])
def test_catalog_removed_project(local_cm: CacheManager, projects_dir: Path, cached: bool):
    """A removed project must be dropped from the catalog,
    whether it is loaded in the cache or not
    """
    ident = "/france/france_parts"

    if cached:
        md, status = local_cm.checkout(local_cm.resolve_path(ident))
        assert status == CheckoutStatus.NEW
        local_cm.update(md, status)  # type: ignore [arg-type]

    catalog = Catalog()

    item = catalog.get_and_update(local_cm, ident)
    assert item is not None
    assert catalog.get(ident) is item

    projects_dir.joinpath("france_parts.qgs").unlink()

    assert catalog.get_and_update(local_cm, ident) is None
    assert catalog.get(ident) is None
