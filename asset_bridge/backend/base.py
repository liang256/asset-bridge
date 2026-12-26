"""The interface every API backend implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Generator
from typing import NamedTuple

from ..core.models import Asset, File, Version


class BackendError(Exception):
    """The backend could not be reached or gave an unusable answer."""


class NotFoundError(BackendError):
    """The id is not in the backend's db, so it is invalid."""


class VersionEntry(NamedTuple):
    version: Version
    file: File


class Backend(ABC):
    """Calls block, so never call them from Blender's main thread."""

    @abstractmethod
    def find_assets(self, query: str = "") -> list[Asset]:
        """Assets whose name contains query (ignoring case) or whose id equals it.

        An empty query returns every asset.
        """

    @abstractmethod
    def get_asset(self, asset_id: str) -> Asset:
        """Raises NotFoundError if there is no such asset."""

    @abstractmethod
    def list_versions(self, asset_id: str) -> list[VersionEntry]:
        """Versions on all branches, newest first. Raises NotFoundError."""

    @abstractmethod
    def download_file(self, file_id: str) -> Generator[bytes, None, None]:
        """Stream the content in chunks. Raises NotFoundError.

        Errors may surface only while iterating. Close it to stop early.
        """
