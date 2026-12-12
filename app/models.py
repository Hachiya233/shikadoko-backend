from datetime import datetime

from sqlalchemy import DateTime, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Detection(Base):
    """エッジAIカメラが送ってきた、シカの検出1回分。"""

    __tablename__ = "detections"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    # 撮影時刻（カメラの GNSS の時刻、UTC）。GNSS の時刻が取れる前は空
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # サーバーが受け取った時刻（UTC）
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    count: Mapped[int]  # FOMO が見つけたシカの数
    score: Mapped[float]  # いちばん確からしいシカの確からしさ（0〜1）
    lat: Mapped[float | None]
    lon: Mapped[float | None]
    fix: Mapped[bool]
    satellites: Mapped[int]
    image_size: Mapped[int]
    # JPEG の中身。一覧では読まない
    image: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
