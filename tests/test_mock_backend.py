import hashlib
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from asset_bridge.core.models import Asset, File, Version
from mock_backend.app import app

client = TestClient(app)


def get(url, **params):
    response = client.get(url, params=params)
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("query, ids", [
    ("", ["asset-xmas-tree", "asset-xmas-tree-spin"]),
    ("SPIN", ["asset-xmas-tree-spin"]),
    ("asset-xmas-tree", ["asset-xmas-tree"]),  # an id matches exactly
    ("nope", []),
])
def test_find_assets(query, ids):
    assert [a["id"] for a in get("/assets", query=query)] == ids


def test_responses_fit_the_data_model():
    for row in get("/assets"):
        asset = Asset(**row)
        assert Asset(**get(f"/assets/{asset.id}")) == asset
        for v in get(f"/assets/{asset.id}/versions"):
            file = File(**v.pop("file"))
            created_at = datetime.fromisoformat(v.pop("created_at"))
            version = Version(**v, file_id=file.id, created_at=created_at)
            assert version.asset_id == asset.id
            assert created_at.tzinfo is not None


def test_versions_are_newest_first_and_history_is_consistent():
    for asset in get("/assets"):
        versions = get(f"/assets/{asset['id']}/versions")
        dates = [v["created_at"] for v in versions]
        assert dates == sorted(dates, reverse=True)
        ids = {v["id"] for v in versions}
        assert set(asset["branches"].values()) <= ids
        assert all(set(v["parent_ids"]) <= ids for v in versions)


def test_download_matches_id_and_size():
    for v in get("/assets/asset-xmas-tree/versions"):
        response = client.get(f"/files/{v['file']['id']}/content")
        assert response.status_code == 200
        assert int(response.headers["content-length"]) == v["file"]["size"]
        assert len(response.content) == v["file"]["size"]
        assert hashlib.sha256(response.content).hexdigest() == v["file"]["id"]


@pytest.mark.parametrize("url", ["/assets/nope", "/assets/nope/versions", "/files/nope/content"])
def test_unknown_ids_are_404(url):
    assert client.get(url).status_code == 404
