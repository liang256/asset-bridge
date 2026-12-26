"""Domain data objects. No io, no bpy.

Runtime state (is it downloaded, progress) and local paths are deliberately not
here: the cache resolves a file id to a path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class File:
    """Immutable content. Doesn't know which version it belongs to."""

    id: str  # sha256 hex digest of the content
    format: str  # how to read it: "usd", "abc"
    ext: str  # original suffix, e.g. ".usda"; the cached copy needs it
    size: int  # bytes


@dataclass(frozen=True)
class Version:
    """A node in an asset's history, like a git commit."""

    id: str
    asset_id: str
    file_id: str
    created_at: datetime  # timezone-aware
    parent_ids: tuple[str, ...] = ()  # () = first, 2+ = merge
    message: str = ""


@dataclass(frozen=True)
class Asset:
    id: str
    name: str
    type: str  # how a DCC should treat it: "model", "animation"
    branches: dict[str, str] = field(default_factory=dict)  # name -> latest version id
