"""Fake asset API. db.json is the database; it points at files in test_assets/.

Run from the repo root:
    .venv/bin/uvicorn mock_backend.app:app --port 8000

Set MOCK_KBPS=50 to limit each download to about 50 KB/s, to see progress.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Iterator
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

DB_PATH = Path(__file__).with_name("db.json")
FILES_DIR = Path(__file__).parent.parent / "test_assets"
CHUNK_SIZE = 8 * 1024
FORMATS = {".usd": "usd", ".usda": "usd", ".usdc": "usd", ".usdz": "usd", ".abc": "abc"}


def _file_info(path: Path) -> dict:
    content = path.read_bytes()
    ext = path.suffix.lower()
    return {
        "id": hashlib.sha256(content).hexdigest(),
        "format": FORMATS[ext],
        "ext": ext,
        "size": len(content),
    }


def _load_db() -> tuple[dict[str, dict], list[dict], dict[str, Path]]:
    """Returns assets by id, versions newest first, and file paths by file id."""
    db = json.loads(DB_PATH.read_text(encoding="utf-8"))
    versions, paths = [], {}
    for row in db["versions"]:
        path = FILES_DIR / row.pop("path")
        info = _file_info(path)
        paths[info["id"]] = path
        versions.append({**row, "file": info})
    versions.sort(key=lambda v: v["created_at"], reverse=True)
    return {a["id"]: a for a in db["assets"]}, versions, paths


ASSETS, VERSIONS, FILE_PATHS = _load_db()

app = FastAPI(title="Asset Bridge mock backend")


@app.get("/assets")
def find_assets(query: str = "") -> list[dict]:
    q = query.strip().lower()
    return [a for a in ASSETS.values() if q in a["name"].lower() or q == a["id"].lower()]


@app.get("/assets/{asset_id}")
def get_asset(asset_id: str) -> dict:
    if asset_id not in ASSETS:
        raise HTTPException(404, "Asset not found")
    return ASSETS[asset_id]


@app.get("/assets/{asset_id}/versions")
def list_versions(asset_id: str) -> list[dict]:
    get_asset(asset_id)
    return [v for v in VERSIONS if v["asset_id"] == asset_id]


def _stream(path: Path, kbps: float) -> Iterator[bytes]:
    with path.open("rb") as f:
        while chunk := f.read(CHUNK_SIZE):
            yield chunk
            if kbps > 0:
                time.sleep(len(chunk) / 1024 / kbps)


@app.get("/files/{file_id}/content")
def file_content(file_id: str) -> StreamingResponse:
    path = FILE_PATHS.get(file_id)
    if path is None:
        raise HTTPException(404, "File not found")
    return StreamingResponse(
        _stream(path, float(os.environ.get("MOCK_KBPS", "0"))),
        media_type="application/octet-stream",
        headers={"Content-Length": str(path.stat().st_size)},
    )
