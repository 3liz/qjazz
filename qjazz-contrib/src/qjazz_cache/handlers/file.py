"""File protocol handler"""

from itertools import chain
from pathlib import Path
from typing import Iterator, Optional

from qgis.core import QgsProject

from qjazz_core import componentmanager, logger

from ..common import (
    PROJECT_SUFFIXES,
    ProjectLoader,
    ProjectMetadata,
    ProtocolHandler,
    Url,
    strip_project_suffix,
)
from ..errors import InvalidCacheRootUrl, ResourceNotAllowed
from ..loader import ProjectLoaderConfig
from ..resources import (
    ResourceObject,
    ResourceReader,
)
from ..storages.file import FileStorageHandler

# Allowed files suffix for projects, by order of precedence
PROJECT_SFX = PROJECT_SUFFIXES


def file_metadata(path: Path) -> ProjectMetadata:
    st = path.stat()
    return ProjectMetadata(
        uri=str(path),
        name=path.stem,
        scheme="file",
        storage="file",
        last_modified=st.st_mtime,
        # A replaced file (i.e by an atomic rename) gets a new inode;
        # size and nanoseconds mtime catch writes in place, even with an
        # older modification time.
        etag=f"{st.st_ino:x}-{st.st_size:x}-{st.st_mtime_ns:x}",
    )


@componentmanager.register_factory("@3liz.org/cache/protocol-handler;1?scheme=file")
class FileProtocolHandler(ProtocolHandler):
    """Handle file protocol"""

    def __init__(self):
        self._storage = FileStorageHandler()

    def _check_filepath(self, path: Path) -> Path:
        """Resolve the project file from the project name

        The given suffix is ignored: the first existing
        project file with a project suffix is returned.
        """
        if not path.is_absolute():
            raise ResourceNotAllowed(f"file path must be absolute not {path}")

        name = strip_project_suffix(str(path))
        for sfx in PROJECT_SFX:
            path = Path(f"{name}{sfx}")
            if path.is_file():
                return path

        raise FileNotFoundError(name)

    def validate_rooturl(self, rooturl: Url, config: ProjectLoaderConfig, is_dynamic: bool = False):
        """Validate the rooturl format
        Note that dynamic path will no be validated
        """
        if not is_dynamic and not Path(rooturl.path).exists():
            raise InvalidCacheRootUrl(f"{rooturl.path} does not exists")

    def resolve_uri(self, uri: Url) -> str:
        """Override"""
        return strip_project_suffix(self._storage.resolve_uri(uri))

    def public_path(self, url: str | Url, location: str, rooturl: Url) -> str:
        """Override"""
        return self._storage.public_path(url, location, rooturl)

    def project_metadata(self, url: Url | ProjectMetadata) -> ProjectMetadata:
        """Override

        The project is always resolved from its name, even from
        metadata: the project file may have been replaced by one
        with another suffix.
        """
        path = Path(url.uri) if isinstance(url, ProjectMetadata) else Path(url.path)
        return file_metadata(self._check_filepath(path))

    def load_project(self, md: ProjectMetadata, load_project_from_uri: ProjectLoader) -> QgsProject:
        """Override"""
        return load_project_from_uri(md.uri)

    def projects(self, url: Url) -> Iterator[ProjectMetadata]:
        """List all projects availables from the given uri"""
        path = Path(url.path)
        if not path.exists():
            logger.warning(f"{path} does not exists")
            return

        if path.is_dir():
            globpattern = "**/*.%s"
            files = chain(*(path.glob(globpattern % sfx) for sfx in ("qgs", "qgz")))
            for p in files:
                yield file_metadata(p)
        else:
            yield file_metadata(path)

    #
    # Implement the ResourceStore Protocol
    #

    def get_resource(self, uri: Url, name: Optional[str] = None) -> Optional[ResourceReader]:
        return self._storage.get_resource(uri, name)

    def list_resources(self, uri: Url, subpath: Optional[str] = None) -> Iterator[ResourceObject]:
        return self._storage.list_resources(uri, subpath)
