from __future__ import annotations

import logging
import os
from collections.abc import Generator
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

load_dotenv()

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_SQLITE_PATH = BACKEND_DIR / "db.sqlite3"
DEFAULT_SQLITE_URL = f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"

DEFAULT_ORDER_STATUSES = (
    "recebido",
    "em preparo",
    "pronto",
    "saiu para entrega",
    "entregue/retirado",
    "cancelado",
)


class Base(DeclarativeBase):
    pass


def _postgres_url() -> str:
    user = os.getenv("POSTGRES_USER", "lanchonete")
    password = os.getenv("POSTGRES_PASSWORD", "lanchonete")
    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "5432")
    name = os.getenv("POSTGRES_DB", "lanchonete")
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}"


def _is_postgres_available(url: str) -> bool:
    probe_engine = create_engine(url, connect_args={"connect_timeout": 2})
    try:
        with probe_engine.connect():
            return True
    except Exception:
        return False
    finally:
        probe_engine.dispose()


def _database_url() -> str:
    configured_url = os.getenv("DATABASE_URL")
    if configured_url and configured_url.startswith("sqlite"):
        return configured_url

    pg_url = configured_url or _postgres_url()
    if _is_postgres_available(pg_url):
        return pg_url

    target = pg_url.rsplit("@", 1)[-1]
    logger.warning(
        "PostgreSQL indisponível (%s); usando banco SQLite local em %s.",
        target,
        DEFAULT_SQLITE_PATH,
    )
    return DEFAULT_SQLITE_URL


DATABASE_URL = _database_url()
IS_SQLITE = DATABASE_URL.startswith("sqlite")

if IS_SQLITE:
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False},
        pool_pre_ping=True,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
else:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    """Create tables when missing and seed required default order statuses."""
    from src.models import OrderStatus

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        existing = set(db.scalars(select(OrderStatus.name)).all())
        missing = [name for name in DEFAULT_ORDER_STATUSES if name not in existing]
        if missing:
            db.add_all(OrderStatus(name=name) for name in missing)
            db.commit()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
