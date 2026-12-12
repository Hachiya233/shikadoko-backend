import pytest
from fastapi.testclient import TestClient

from app.main import app

KEY = {"X-API-Key": "test-key"}
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100 + b"\xff\xd9"  # 中身は問わず、先頭が JPEG の印になっていればよい


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def post(client, params, body=JPEG, headers=None, content_type="image/jpeg"):
    h = {**KEY, "Content-Type": content_type} if headers is None else headers
    return client.post("/api/detections", params=params, content=body, headers=h)


BASE = {"device_id": "cam-01", "count": 2, "score": 0.87}


def test_healthz_needs_no_key(client):
    assert client.get("/healthz").json() == {"ok": True}


def test_post_and_read_back(client):
    params = {**BASE, "timestamp_utc": "2026-12-05T01:23:45Z", "lat": 43.33, "lon": 145.58, "fix": 1, "satellites": 9}
    r = post(client, params)
    assert r.status_code == 201
    d = r.json()
    assert d["device_id"] == "cam-01"
    assert d["count"] == 2 and d["score"] == 0.87
    assert d["captured_at"].startswith("2026-12-05T01:23:45")
    assert d["fix"] is True and d["lat"] == 43.33
    assert d["image_size"] == len(JPEG)

    listed = client.get("/api/detections", headers=KEY).json()
    assert listed[0]["id"] == d["id"]
    assert client.get(f"/api/detections/{d['id']}", headers=KEY).json()["satellites"] == 9

    img = client.get(d["image_url"], headers=KEY)
    assert img.status_code == 200
    assert img.headers["content-type"] == "image/jpeg"
    assert img.content == JPEG


def test_blank_timestamp_and_no_fix(client):
    # GNSS の時刻が取れる前・測位できないとき（カメラの CSV では空欄）
    r = post(client, {**BASE, "timestamp_utc": "", "fix": 0})
    assert r.status_code == 201
    assert r.json()["captured_at"] is None
    assert r.json()["lat"] is None


def test_list_filters_by_device_and_is_newest_first(client):
    a = post(client, {**BASE, "device_id": "cam-a"}).json()
    b = post(client, {**BASE, "device_id": "cam-a"}).json()
    post(client, {**BASE, "device_id": "cam-b"})
    listed = client.get("/api/detections", params={"device_id": "cam-a"}, headers=KEY).json()
    assert [d["id"] for d in listed][:2] == [b["id"], a["id"]]
    assert all(d["device_id"] == "cam-a" for d in listed)


def test_api_key_required(client):
    assert post(client, BASE, headers={"Content-Type": "image/jpeg"}).status_code == 401
    assert post(client, BASE, headers={"X-API-Key": "wrong", "Content-Type": "image/jpeg"}).status_code == 401
    assert client.get("/api/detections").status_code == 401


def test_rejects_bad_body(client):
    assert post(client, BASE, body=b"not a jpeg").status_code == 400
    assert post(client, BASE, content_type="application/octet-stream").status_code == 415
    assert post(client, BASE, body=b"\xff\xd8" + b"\x00" * (2 * 1024 * 1024)).status_code == 413


def test_rejects_bad_params(client):
    assert post(client, {**BASE, "score": 1.5}).status_code == 422
    assert post(client, {**BASE, "timestamp_utc": "yesterday"}).status_code == 422
    assert post(client, {"count": 1, "score": 0.5}).status_code == 422  # device_id がない


def test_missing_detection(client):
    assert client.get("/api/detections/999999", headers=KEY).status_code == 404
    assert client.get("/api/detections/999999/image", headers=KEY).status_code == 404


def test_bearer_token(client):
    h = {"Authorization": "Bearer test-key", "Content-Type": "image/jpeg"}
    assert post(client, BASE, headers=h).status_code == 201
    h["Authorization"] = "Bearer wrong"
    assert post(client, BASE, headers=h).status_code == 401


def test_compact_endpoint_for_device(client):
    # GS2200M の AT コマンド（120 バイト）に収まる短い URL
    path = "/api/up?d=cam01&c=2&s=0.912&t=20261205T012345Z&la=43.33333&lo=145.58333&f=1&n=12"
    assert len(path) <= 88
    r = client.post(path, content=JPEG, headers={"Authorization": "Bearer test-key", "Content-Type": "image/jpeg"})
    assert r.status_code == 201
    d = r.json()
    assert d["device_id"] == "cam01" and d["count"] == 2 and d["score"] == 0.912
    assert d["captured_at"].startswith("2026-12-05T01:23:45")
    assert d["lat"] == 43.33333 and d["fix"] is True and d["satellites"] == 12


def test_chunked_body(client):
    # GS2200M は POST の本文を chunked で送る
    def chunks():
        yield JPEG[:50]
        yield JPEG[50:]

    r = client.post("/api/up?d=cam01&c=1&s=0.5", content=chunks(),
                    headers={"Authorization": "Bearer test-key", "Content-Type": "image/jpeg"})
    assert r.status_code == 201
    assert r.json()["image_size"] == len(JPEG)


def test_public_sightings_hides_device_and_rounds_to_mesh(client):
    up = {"Authorization": "Bearer test-key", "Content-Type": "image/jpeg"}
    # 同じマス（約1km）の中の2か所と、別のマス、測位なし、シカ0の検出
    for path in [
        "/api/up?d=secretcam&c=2&s=0.9&la=44.10010&lo=142.30010&f=1",
        "/api/up?d=secretcam&c=1&s=0.8&la=44.10050&lo=142.30500&f=1",
        "/api/up?d=othercam&c=3&s=0.7&la=42.90010&lo=143.20010&f=1",
        "/api/up?d=secretcam&c=5&s=0.9",
        "/api/up?d=secretcam&c=0&s=0.1&la=43.0&lo=141.0&f=1",
    ]:
        assert client.post(path, content=JPEG, headers=up).status_code == 201

    r = client.get("/api/public/sightings")  # API キーなし
    assert r.status_code == 200
    body = r.json()
    text = r.text
    assert "secretcam" not in text and "othercam" not in text and "device" not in text
    assert "image" not in text
    cells = {(c["lat"], c["lon"]): c for c in body["cells"]}
    # 44.1001 / 142.3001 と 44.1005 / 142.3050 は同じ3次メッシュ（中心 44.10417, 142.30625）
    same = cells[(44.10417, 142.30625)]
    assert same["count"] == 3 and same["detections"] == 2
    assert any(c["count"] == 3 and c["detections"] == 1 for c in body["cells"])
    assert body["total"] >= 6
    # 返す座標は必ずマスの中心（元の座標は出さない）
    assert (44.1001, 142.3001) not in cells
    assert r.headers["cache-control"].startswith("public")


def test_public_sightings_days_range(client):
    assert client.get("/api/public/sightings", params={"days": 0}).status_code == 422
    assert client.get("/api/public/sightings", params={"days": 400}).status_code == 422
    assert client.get("/api/public/sightings", params={"days": 7}).json()["days"] == 7
