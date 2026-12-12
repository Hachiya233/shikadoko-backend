"""しかどこ backend：エッジAIカメラからシカの検出（画像と検知データ）を受け取る API。

端末は検出のたびに、JPEG を本文にして POST /api/detections（または短い名前の POST /api/up）へ送る。
検知データはクエリパラメータで渡す（マイコンで multipart を組み立てなくて済むように）。
すべての API（/healthz 以外）に API キーが要る。X-API-Key ヘッダーか Authorization: Bearer で渡す
（Wi-Fi モジュール GS2200M は独自のヘッダーを付けられないので、端末は Authorization を使う）。
"""

import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Base, engine, get_session
from .models import Detection

MAX_IMAGE_BYTES = int(os.environ.get("MAX_IMAGE_BYTES", 2 * 1024 * 1024))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)  # 試作なのでマイグレーションは使わず、なければ作る
    yield


app = FastAPI(title="しかどこ backend", version="0.1.0", lifespan=lifespan)


def require_api_key(
    x_api_key: Annotated[str | None, Header()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    expected = os.environ.get("API_KEY")
    if not expected:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "サーバーに API_KEY が設定されていません")
    given = x_api_key
    if given is None and authorization and authorization.lower().startswith("bearer "):
        given = authorization[7:].strip()
    if given is None or not secrets.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "API キーが違います")


SessionDep = Annotated[Session, Depends(get_session)]


class DetectionOut(BaseModel):
    id: int
    device_id: str
    captured_at: datetime | None
    received_at: datetime
    count: int
    score: float
    lat: float | None
    lon: float | None
    fix: bool
    satellites: int
    image_size: int
    image_url: str


def _utc(t: datetime | None) -> datetime | None:
    # SQLite はタイムゾーンを持たずに返すので、UTC として扱う
    if t is None or t.tzinfo is not None:
        return t
    return t.replace(tzinfo=timezone.utc)


def _out(d: Detection) -> DetectionOut:
    return DetectionOut(
        id=d.id,
        device_id=d.device_id,
        captured_at=_utc(d.captured_at),
        received_at=_utc(d.received_at),
        count=d.count,
        score=d.score,
        lat=d.lat,
        lon=d.lon,
        fix=d.fix,
        satellites=d.satellites,
        image_size=d.image_size,
        image_url=f"/api/detections/{d.id}/image",
    )


def _parse_timestamp(value: str | None) -> datetime | None:
    """ISO 8601 の UTC（例 2026-12-05T01:23:45Z、短い形 20261205T012345Z も可）。空なら None。"""
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, f"timestamp_utc の形が違います: {value}")
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


@app.get("/healthz")
def healthz():
    return {"ok": True}


async def _store(
    request: Request,
    session: Session,
    *,
    device_id: str,
    count: int,
    score: float,
    timestamp_utc: str | None,
    lat: float | None,
    lon: float | None,
    fix: int,
    satellites: int,
) -> DetectionOut:
    """本文の JPEG と検知データを1件保存する。"""
    if not request.headers.get("content-type", "").startswith("image/jpeg"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "本文は image/jpeg で送ってください")
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "画像が大きすぎます")
    body = await request.body()
    if len(body) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "画像が大きすぎます")
    if not body.startswith(b"\xff\xd8"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "本文が JPEG ではありません")

    d = Detection(
        device_id=device_id,
        captured_at=_parse_timestamp(timestamp_utc),
        received_at=datetime.now(timezone.utc),
        count=count,
        score=score,
        lat=lat,
        lon=lon,
        fix=bool(fix),
        satellites=satellites,
        image_size=len(body),
        image=body,
    )
    session.add(d)
    session.commit()
    return _out(d)


@app.post(
    "/api/detections",
    status_code=status.HTTP_201_CREATED,
    response_model=DetectionOut,
    dependencies=[Depends(require_api_key)],
)
async def create_detection(
    request: Request,
    session: SessionDep,
    device_id: Annotated[str, Query(min_length=1, max_length=64)],
    count: Annotated[int, Query(ge=0)],
    score: Annotated[float, Query(ge=0, le=1)],
    timestamp_utc: str | None = None,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
    fix: Annotated[int, Query(ge=0, le=1)] = 0,
    satellites: Annotated[int, Query(ge=0)] = 0,
):
    """検出を1件受け取る。本文は JPEG（Content-Type: image/jpeg）。"""
    return await _store(
        request, session, device_id=device_id, count=count, score=score, timestamp_utc=timestamp_utc,
        lat=lat, lon=lon, fix=fix, satellites=satellites,
    )


@app.post(
    "/api/up",
    status_code=status.HTTP_201_CREATED,
    response_model=DetectionOut,
    dependencies=[Depends(require_api_key)],
)
async def create_detection_compact(
    request: Request,
    session: SessionDep,
    d: Annotated[str, Query(min_length=1, max_length=64, description="device_id")],
    c: Annotated[int, Query(ge=0, description="count")],
    s: Annotated[float, Query(ge=0, le=1, description="score")],
    t: Annotated[str | None, Query(description="timestamp_utc（20261205T012345Z）")] = None,
    la: Annotated[float | None, Query(ge=-90, le=90, description="lat")] = None,
    lo: Annotated[float | None, Query(ge=-180, le=180, description="lon")] = None,
    f: Annotated[int, Query(ge=0, le=1, description="fix")] = 0,
    n: Annotated[int, Query(ge=0, description="satellites")] = 0,
):
    """端末用。/api/detections と同じだが、パラメータの名前が短い。

    Wi-Fi モジュール GS2200M の AT コマンドは 120 バイトまでなので、URL を短くするため。
    """
    return await _store(
        request, session, device_id=d, count=c, score=s, timestamp_utc=t, lat=la, lon=lo, fix=f, satellites=n,
    )


@app.get("/api/detections", response_model=list[DetectionOut], dependencies=[Depends(require_api_key)])
def list_detections(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    device_id: str | None = None,
):
    """新しい順の一覧。画像は image_url から取る。"""
    q = select(Detection).order_by(Detection.id.desc()).limit(limit)
    if device_id:
        q = q.where(Detection.device_id == device_id)
    return [_out(d) for d in session.scalars(q)]


@app.get("/api/detections/{detection_id}", response_model=DetectionOut, dependencies=[Depends(require_api_key)])
def get_detection(detection_id: int, session: SessionDep):
    d = session.get(Detection, detection_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "見つかりません")
    return _out(d)


@app.get(
    "/api/detections/{detection_id}/image",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
    dependencies=[Depends(require_api_key)],
)
def get_detection_image(detection_id: int, session: SessionDep):
    d = session.get(Detection, detection_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "見つかりません")
    return Response(content=d.image, media_type="image/jpeg")
