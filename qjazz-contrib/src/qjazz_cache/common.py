"""Common definitions"""

import urllib.parse

from abc import abstractmethod
from dataclasses import dataclass
from typing import (
    Iterator,
    Optional,
    Protocol,
    runtime_checkable,
)

from qgis.core import QgsProject

from .loader import ProjectLoaderConfig, load_project_from_uri

Url = urllib.parse.SplitResult

# Project files suffixes
PROJECT_SUFFIXES = (".qgs", ".qgz")


def strip_project_suffix(path: str) -> str:
    """Remove the project suffix, if any"""
    for sfx in PROJECT_SUFFIXES:
        if path.endswith(sfx):
            return path.removesuffix(sfx)
    return path


@dataclass(frozen=True)
class ProjectMetadata:
    uri: str
    name: str
    scheme: str
    storage: Optional[str]
    # Informative only: use `etag` for checking changes
    last_modified: float
    # Opaque identifier of the project's version, computed
    # by the protocol handler from what is relevant for
    # detecting a modified resource.
    etag: str

    def has_changed(self, other: "ProjectMetadata") -> bool:
        """Return True if the project has changed compared to `other`"""
        return self.etag != other.etag


class ProjectLoader(Protocol):
    def __call__(self, uri: str) -> QgsProject: ...


@runtime_checkable
class ProtocolHandler(Protocol):
    """Protocol class for protocol handler"""

    @abstractmethod
    def validate_rooturl(self, rooturl: Url, config: ProjectLoaderConfig, is_dynamic: bool = False):
        """Validate the rooturl format"""
        ...

    @abstractmethod
    def resolve_uri(self, url: Url) -> str:
        """Sanitize uri for using as catalog key entry

        The url designates a project by an abstract name
        (i.e project suffixes are a convenience). The returned
        uri must ensure unicity of the project and is used as the
        cache key.

        It must not depend on the existence of the resource, and
        must be idempotent with the uri of the project's metadata, i.e:
        `resolve_uri(validate_url(project_metadata(url).uri)) == resolve_uri(url)`
        """

    @abstractmethod
    def public_path(self, uri: str | Url, location: str, rooturl: Url) -> str:
        """Given a search path and an uri corressponding to
        a resolved_uri for this handler, it returns the uri
        usable relative to the search path.

        This is practically the reverse of a
        `CacheManager::resolve_path + resolve_url` calls

        Use it if you need to return a public path for callers
        """

    @abstractmethod
    def project_metadata(self, url: Url | ProjectMetadata) -> ProjectMetadata:
        """Return project metadata"""

    @abstractmethod
    def load_project(self, md: ProjectMetadata, loader: ProjectLoader) -> QgsProject:
        """Return project loaded from ProjectLoaderClosure"""
        ...

    def project(self, md: ProjectMetadata, config: ProjectLoaderConfig) -> QgsProject:
        """Return project associated with metadata"""
        self.check_loader_config(config)
        return self.load_project(md, lambda uri: load_project_from_uri(uri, config))

    def check_loader_config(self, config: ProjectLoaderConfig):
        """Check configuration"""
        pass

    @abstractmethod
    def projects(self, uri: Url) -> Iterator[ProjectMetadata]:
        """List all projects availables from the given uri"""
