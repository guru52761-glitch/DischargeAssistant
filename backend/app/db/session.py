"""SQLAlchemy engine/session.

Dev default is SQLite (zero setup). Set DATABASE_URL to PostgreSQL for parity
with production (`postgresql+psycopg://...`). UUID primary keys are stored as
36-char strings so the same models run on both engines; DATABASE_SCHEMA.md
documents the PostgreSQL intent. Enum columns are stored as text with CHECK-free
validation in the application layer for the same reason.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings


def _make_engine(url: str | None = None):
    url = url or settings.database_url
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        # Ensure the parent directory of the SQLite file exists.
        from pathlib import Path

        db_path = url.split("///", 1)[-1]
        if db_path and db_path != ":memory:":
            p = Path(db_path)
            if not p.is_absolute():
                p = Path(__file__).resolve().parents[2] / p
            p.parent.mkdir(parents=True, exist_ok=True)
    eng = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(eng, "connect")
        def _fk_on(dbapi_conn, _):  # pragma: no cover - driver hook
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    return eng


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db() -> None:
    """Create tables for dev/test (no Alembic run needed to boot)."""
    from app.db import models  # noqa: F401  (register mappers)

    models.Base.metadata.create_all(bind=engine)
