"""SQLAlchemy engine, session factory and FastAPI session dependency."""
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


SessionLocal = sessionmaker(autoflush=False, expire_on_commit=False)
_engine: Engine | None = None


def init_engine(url: str) -> Engine:
    """Create the engine (SQLite: WAL + foreign keys) and bind the session factory to it."""
    global _engine
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    _engine = create_engine(url, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {})
    if url.startswith("sqlite"):
        @event.listens_for(_engine, "connect")
        def _pragmas(conn, _):
            cur = conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    SessionLocal.configure(bind=_engine)
    return _engine


DATA_TABLES = ("merchant_days", "episodes", "incidents", "rule_alerts", "network_findings")


def sync_schema(engine: Engine) -> bool:
    """Data tables are rebuilt by every pipeline run, so when their columns changed (new engine outputs) they are
    dropped and recreated; accounts, runs and datasets are never touched. Returns True if a reload is needed."""
    from sqlalchemy import inspect
    insp = inspect(engine)
    stale = []
    for name in DATA_TABLES:
        if insp.has_table(name):
            have = {c["name"] for c in insp.get_columns(name)}
            want = {c.name for c in Base.metadata.tables[name].columns}
            if want - have:
                stale.append(Base.metadata.tables[name])
    if stale:
        Base.metadata.drop_all(engine, tables=stale)
    Base.metadata.create_all(engine)
    return bool(stale)


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("database engine not initialised")
    return _engine


def get_db() -> Iterator[Session]:
    """Yield a session and always close it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
