"""データベースの接続。

DATABASE_URL があればそれを使う（Render では Postgres の接続文字列）。なければ手元の SQLite。
"""

import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "sqlite:///./shikadoko.db")
    # Render の接続文字列は postgres:// か postgresql:// で始まる。ドライバに psycopg（v3）を使わせる
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def make_engine(url: str):
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kwargs["poolclass"] = StaticPool  # テスト用のメモリ上の DB を接続間で共有する
        return create_engine(url, **kwargs)
    return create_engine(url, pool_pre_ping=True)


engine = make_engine(database_url())
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_session():
    with SessionLocal() as session:
        yield session
