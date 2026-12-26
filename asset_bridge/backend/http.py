"""Backend over the REST API. Standard library only, so nothing to bundle."""

from __future__ import annotations

import json
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import datetime
from http.client import HTTPException, HTTPResponse
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import urlopen

from ..core.models import Asset, File, Version
from .base import Backend, BackendError, NotFoundError, VersionEntry

CHUNK_SIZE = 64 * 1024


class HttpBackend(Backend):
    def __init__(self, base_url: str, timeout: float = 10.0) -> None:
        if not base_url.startswith(("http://", "https://")):
            raise ValueError(f"Not an http(s) URL: {base_url!r}")
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout  # per blocking socket call, not for a whole download

    def find_assets(self, query: str = "") -> list[Asset]:
        rows = self._get_json("/assets?" + urlencode({"query": query}))
        with _parsing():
            return [_asset(row) for row in rows]

    def get_asset(self, asset_id: str) -> Asset:
        row = self._get_json(f"/assets/{_quote(asset_id)}")
        with _parsing():
            return _asset(row)

    def list_versions(self, asset_id: str) -> list[VersionEntry]:
        rows = self._get_json(f"/assets/{_quote(asset_id)}/versions")
        with _parsing():
            entries = [_version_entry(row) for row in rows]
            return sorted(entries, key=lambda e: e.version.created_at, reverse=True)

    def download_file(self, file_id: str) -> Generator[bytes, None, None]:
        with self._open(f"/files/{_quote(file_id)}/content") as response:
            # read1 returns what has arrived, so progress stays live on slow links
            while chunk := response.read1(CHUNK_SIZE):
                yield chunk

    def _get_json(self, path: str) -> Any:
        with self._open(path) as response:
            body = response.read()
        with _parsing():
            return json.loads(body)

    @contextmanager
    def _open(self, path: str) -> Iterator[HTTPResponse]:
        url = self._base_url + path
        try:
            with urlopen(url, timeout=self._timeout) as response:
                yield response
        except HTTPError as e:
            e.close()
            if e.code == 404:
                raise NotFoundError(f"Not found: {url}") from e
            raise BackendError(f"HTTP {e.code} from {url}") from e
        except (OSError, HTTPException) as e:  # includes URLError and timeouts
            raise BackendError(f"Cannot reach {url}: {e}") from e


def _quote(value: str) -> str:
    return quote(value, safe="")


@contextmanager
def _parsing() -> Iterator[None]:
    try:
        yield
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise BackendError(f"Unexpected response from the backend: {e!r}") from e


def _asset(row: dict[str, Any]) -> Asset:
    return Asset(id=row["id"], name=row["name"], type=row["type"], branches=dict(row["branches"]))


def _version_entry(row: dict[str, Any]) -> VersionEntry:
    f = row["file"]
    file = File(id=f["id"], format=f["format"], ext=f["ext"], size=int(f["size"]))
    created_at = datetime.fromisoformat(row["created_at"])
    if created_at.tzinfo is None:
        raise ValueError("created_at has no timezone")
    version = Version(
        id=row["id"],
        asset_id=row["asset_id"],
        file_id=file.id,
        created_at=created_at,
        parent_ids=tuple(row["parent_ids"]),
        message=row["message"],
    )
    return VersionEntry(version, file)
