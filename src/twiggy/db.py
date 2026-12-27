"""Engine / session management. SQLite for dev, any SQLAlchemy URL (Postgres) in production."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import get_settings

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def init_engine(url: str | None = None) -> Engine:
    """(Re)initialise the global engine. Tests call this with an isolated database URL."""
    global _engine, _factory
    url = url or get_settings().database_url
    kwargs: dict = {"future": True, "pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        if ":memory:" in url or url == "sqlite://":
            kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()

    if _engine is not None:
        _engine.dispose()
    _engine, _factory = engine, sessionmaker(engine, expire_on_commit=False, future=True)
    return engine


def get_engine() -> Engine:
    return _engine or init_engine()


def insert_if_missing(session: Session, model, **values) -> bool:
    """Insert one row, or do nothing if another request already created it. Returns True if it was inserted."""
    dialect = postgresql if session.get_bind().dialect.name == "postgresql" else sqlite
    table = model.__table__
    stmt = dialect.insert(table).values(**values).on_conflict_do_nothing().returning(*table.primary_key.columns)
    return session.execute(stmt).first() is not None  # rowcount is not reliable on Postgres here


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope: commit on success, rollback on any exception."""
    if _factory is None:
        init_engine()
    assert _factory is not None
    session = _factory()
    try:
        yield session
        session.commit()
        for hook in session.info.pop("after_commit", []):  # e.g. publish events only once data is durable
            try:
                hook()
            except Exception:  # pragma: no cover - hooks must never break a committed request
                import logging

                logging.getLogger(__name__).exception("after_commit hook failed")
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
