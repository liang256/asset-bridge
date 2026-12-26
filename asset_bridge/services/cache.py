"""Downloaded files on local disk: <root>/<file_id><ext>."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from collections.abc import Iterable
from pathlib import Path

from ..core.models import File

# These become a file name and come from a server, so never trust them blindly.
_FILE_ID = re.compile(r"[0-9a-f]{64}")
_EXT = re.compile(r"\.[A-Za-z0-9]+")


class CorruptFileError(Exception):
    """The received content doesn't match the file's size or id."""


class FileCache:
    def __init__(self, root: str | os.PathLike[str]) -> None:
        self._root = Path(root)

    def path_for(self, file: File) -> Path:
        """Where the file is, or would be, cached. Raises ValueError on an unsafe id or ext."""
        for pattern, value in ((_FILE_ID, file.id), (_EXT, file.ext)):
            if not pattern.fullmatch(value):
                raise ValueError(f"Unsafe for a file path: {value!r}")
        return self._root / (file.id + file.ext)

    def has(self, file: File) -> bool:
        """Checks the size only. The hash was checked when the file was stored."""
        try:
            return self.path_for(file).stat().st_size == file.size
        except FileNotFoundError:
            return False

    def store(self, file: File, chunks: Iterable[bytes]) -> Path:
        """Write chunks to a temp file, verify it, then move it into place.

        A partial or corrupt file never appears at the final path.
        """
        path = self.path_for(file)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".", suffix=".part")
        try:
            digest, received = hashlib.sha256(), 0
            with os.fdopen(fd, "wb") as out:
                for chunk in chunks:
                    received += len(chunk)
                    if received > file.size:
                        break
                    digest.update(chunk)
                    out.write(chunk)
            if received != file.size or digest.hexdigest() != file.id:
                raise CorruptFileError("Downloaded content doesn't match the expected file")
            os.replace(temp, path)
        except BaseException:
            os.unlink(temp)
            raise
        return path
