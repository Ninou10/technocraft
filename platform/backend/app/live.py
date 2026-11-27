"""Real-time analysis (FR-16): read new transactions from the bank's database at a fixed period, clean them, add them
to the transactions already loaded (nothing is removed) and re-score what changed.

One refresh (`refresh`):
  1. read, read-only, the rows of the configured table after the saved read position (`cursor`);
  2. clean them with the AI engine's own rules; card numbers become tokens IN MEMORY only (never stored, NFR-02);
  3. re-run the model on the loaded file + every live row (the 28-day reference needs the earlier days), ~5 s;
  4. store only the difference (pipeline.apply_changes): new transactions are appended, changed merchant-days,
     episodes and merchants are updated;
  5. add an entry to the change log (topics, dates, merchants, categories) and bump the data version: each browser
     re-fetches only the components whose data is concerned.
The cursor, the stored rows and the change log are committed in one transaction: a failed refresh changes nothing and
the same rows are read again next time, so each row is added exactly once.

A live day is scored only once complete (pipeline.open_day_for); until then its transactions are shown, not scored.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import sqlalchemy as sa
from sqlalchemy import func, select
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from . import pipeline
from .config import BACKEND_DIR, get_settings
from .db import SessionLocal
from .models import Dataset, LiveFetch, LiveSource, LiveState, PipelineRun, Transaction

log = logging.getLogger("platform.live")

REQUIRED = ["merchant_id", "masked_pan", "transaction_date", "amount", "payment_channel", "transaction_status",
            "merchant_category"]
DRIVERS = {"sqlite": ("SQLite", None, None), "postgresql": ("PostgreSQL", "postgresql+psycopg2", "psycopg2-binary"),
           "mysql": ("MySQL / MariaDB", "mysql+pymysql", "pymysql")}
IDENT = r"[A-Za-z_][A-Za-z0-9_]{0,62}"
TABLE_RE = re.compile(rf"^{IDENT}(\.{IDENT})?$")
MERCHANT_RE = r"^MER-\d{1,8}$"
BATCH = 20_000                 # rows per query
MAX_PER_REFRESH = 200_000      # rows per refresh (the rest is read at the next refresh)
KEEP_CHANGES = 50              # change-log entries kept for the browsers
KEEP_FETCHES = 200             # refresh-history rows kept
MIN_INTERVAL, MAX_INTERVAL = 10, 3600


class LiveError(Exception):
    """A problem with the bank database or its table, shown to the administrator as is."""


# Live rows, cleaned, kept in memory only: they carry card tokens, which are never written to the platform database.
# After a restart they are read again from the bank database (rows up to the saved cursor).
_cache: dict = {"key": None, "df": None, "stored": 0}


# ---- configuration --------------------------------------------------------------------------------------------------

def _keys() -> tuple[bytes, bytes]:
    master = hashlib.sha256(("live-source-password:" + get_settings().secret_key).encode()).digest()
    return hmac.new(master, b"encrypt", hashlib.sha256).digest(), hmac.new(master, b"authenticate", hashlib.sha256).digest()


def _stream(key: bytes, nonce: bytes, n: int) -> bytes:
    out = b"".join(hmac.new(key, nonce + i.to_bytes(4, "big"), hashlib.sha256).digest() for i in range(n // 32 + 1))
    return out[:n]


def encrypt(password: str) -> str:
    """Encrypt the database password at rest (HMAC-SHA256 key stream + authentication tag, key from SECRET_KEY)."""
    if not password:
        return ""
    enc, mac = _keys()
    nonce, data = secrets.token_bytes(16), password.encode()
    ct = bytes(a ^ b for a, b in zip(data, _stream(enc, nonce, len(data))))
    return "v1." + base64.urlsafe_b64encode(nonce + ct + hmac.new(mac, nonce + ct, hashlib.sha256).digest()).decode()


def decrypt(token: str) -> str:
    if not token:
        return ""
    enc, mac = _keys()
    try:
        raw = base64.urlsafe_b64decode(token.removeprefix("v1.").encode())
    except ValueError:
        raw = b""
    nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
    if len(raw) < 48 or not hmac.compare_digest(tag, hmac.new(mac, nonce + ct, hashlib.sha256).digest()):
        raise LiveError("The saved database password cannot be read (the server secret key changed): enter it again")
    return bytes(a ^ b for a, b in zip(ct, _stream(enc, nonce, len(ct)))).decode()


def get_source(db) -> LiveSource | None:
    return db.get(LiveSource, 1)


def get_state(db) -> LiveState:
    st = db.get(LiveState, 1)
    if st is None:
        st = LiveState(id=1)
        db.add(st)
        db.flush()
    return st


def source_key(cfg) -> str:
    """Identity of the source: changing it means the rows already read belong to another source."""
    parts = [cfg.driver, cfg.sqlite_path if cfg.driver == "sqlite" else f"{cfg.host}:{cfg.port}/{cfg.database}",
             cfg.table_name, cfg.cursor_column]
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:32]


def split_table(name: str) -> tuple[str | None, str]:
    if not TABLE_RE.match(name or ""):
        raise LiveError("Invalid table name")
    schema, _, table = name.rpartition(".")
    return schema or None, table


def sqlite_file(path: str) -> Path:
    p = Path((path or "").strip()).expanduser()
    if not str(path or "").strip():
        raise LiveError("Enter the path of the SQLite database file")
    p = (p if p.is_absolute() else BACKEND_DIR / p).resolve()
    own = get_settings().database_url
    if own.startswith("sqlite:///") and Path(own.removeprefix("sqlite:///")).resolve() == p:
        raise LiveError("This is the platform's own database: choose the bank's database")
    if not p.is_file():
        raise LiveError(f"SQLite file not found: {p}")
    return p


def connect(cfg, password: str | None = None) -> Engine:
    """Return a read-only engine on the bank database (no connection pool: one short connection per refresh)."""
    if cfg.driver == "sqlite":
        uri = sqlite_file(cfg.sqlite_path).as_uri() + "?mode=ro"
        return sa.create_engine("sqlite://", poolclass=NullPool,
                                creator=lambda: sqlite3.connect(uri, uri=True, check_same_thread=False, timeout=5))
    if cfg.driver not in DRIVERS:
        raise LiveError("Unknown database type")
    label, dialect, package = DRIVERS[cfg.driver]
    if not cfg.host or not cfg.database:
        raise LiveError("Enter the host and the database name")
    pw = decrypt(cfg.password_enc) if password is None else password
    url = URL.create(dialect, username=cfg.username or None, password=pw or None, host=cfg.host, port=cfg.port,
                     database=cfg.database)
    try:
        return sa.create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 5})
    except ModuleNotFoundError:
        raise LiveError(f"The {label} driver is not installed on the server (pip install {package})")


def describe(e: Exception, password: str = "") -> str:
    """A short message for the administrator, never containing the password."""
    if isinstance(e, LiveError):
        msg = str(e)
    else:
        detail = str(getattr(e, "orig", None) or e).strip().splitlines()
        msg = f"Cannot read the bank database: {detail[0] if detail else type(e).__name__}"
    if password:
        msg = msg.replace(password, "***")
    return msg[:400]


def check_columns(engine: Engine, cfg) -> None:
    schema, table = split_table(cfg.table_name)
    insp = sa.inspect(engine)
    if not insp.has_table(table, schema=schema):
        raise LiveError(f"Table not found: {cfg.table_name}")
    present = {c["name"] for c in insp.get_columns(table, schema=schema)}
    missing = [c for c in dict.fromkeys([cfg.cursor_column, *REQUIRED]) if c not in present]
    if missing:
        raise LiveError(f"Missing column(s) in {cfg.table_name}: {', '.join(missing)}")


def _table(cfg):
    schema, name = split_table(cfg.table_name)
    cols = list(dict.fromkeys([cfg.cursor_column, *REQUIRED]))
    return sa.table(name, *[sa.column(c) for c in cols], schema=schema), cols


def _cursor_out(v) -> tuple[str, str]:
    if isinstance(v, (bool, np.bool_)):
        return str(v), "text"
    if isinstance(v, (int, np.integer)):
        return str(int(v)), "int"
    if isinstance(v, (float, np.floating)):
        return repr(float(v)), "num"
    if isinstance(v, (datetime, pd.Timestamp)):
        return pd.Timestamp(v).isoformat(sep=" "), "time"
    return str(v), "text"


def _cursor_in(s: str, kind: str):
    return {"int": int, "num": float, "time": lambda x: pd.Timestamp(x).to_pydatetime()}.get(kind, str)(s)


def read_rows(engine: Engine, cfg, after: str | None, kind: str, upto: str | None = None,
              limit: int = MAX_PER_REFRESH) -> tuple[pd.DataFrame, str | None, str]:
    """Read rows with after < cursor <= upto, in cursor order; return (rows, last cursor read, cursor kind).

    When a batch is full, the rows sharing its last cursor value are left for the next query, so a cursor that is not
    unique (a timestamp) never splits a group of rows.
    """
    t, cols = _table(cfg)
    cur = t.c[cfg.cursor_column]
    frames, n = [], 0
    with engine.connect() as conn:
        while n < limit:
            q = select(*[t.c[c] for c in cols]).where(cur.is_not(None)).order_by(cur).limit(BATCH)
            if after is not None:
                q = q.where(cur > _cursor_in(after, kind))
            if upto is not None:
                q = q.where(cur <= _cursor_in(upto, kind))
            rows = conn.execute(q).mappings().all()
            if not rows:
                break
            df = pd.DataFrame([dict(r) for r in rows], columns=cols)
            full = len(df) == BATCH
            if full:
                keep = df[cfg.cursor_column] != df[cfg.cursor_column].iloc[-1]
                if keep.any():
                    df = df[keep]
            after, kind = _cursor_out(df[cfg.cursor_column].iloc[-1])
            frames.append(df)
            n += len(df)
            if not full:
                break
    return (pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=cols)), after, kind


def _text(v):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, (datetime, pd.Timestamp)):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return str(v)


def prepare(raw: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Clean rows read from the bank database with the engine's rules; return (cleaned rows, rows removed)."""
    if raw.empty:
        return pd.DataFrame(), 0
    df = raw[REQUIRED].copy()
    for c in REQUIRED:
        if c != "amount":
            df[c] = df[c].map(_text)
    df["masked_pan"] = df["masked_pan"].fillna("unknown")
    ok = df["merchant_id"].fillna("").str.strip().str.match(MERCHANT_RE)
    bad = int((~ok).sum())
    df = df[ok]
    if df.empty:
        return pd.DataFrame(), bad
    clean = pipeline.engine_modules()[0]
    cleaned, _ = clean(df)
    cleaned = cleaned.drop(columns=["card_bin"])  # card BIN: not used by the model, not kept
    return cleaned, bad + len(df) - len(cleaned)


# ---- refresh ----------------------------------------------------------------------------------------------------------

def _warm(engine: Engine, cfg, st: LiveState) -> pd.DataFrame:
    """Return the live rows already added (from memory, or read again from the bank after a restart)."""
    key = source_key(cfg)
    if _cache["key"] == key and _cache["df"] is not None:
        return _cache["df"]
    df = pd.DataFrame()
    if st.cursor is not None and st.cursor != st.start_cursor:
        raw, _, _ = read_rows(engine, cfg, st.start_cursor, st.cursor_kind, upto=st.cursor, limit=10**9)
        df, _ = prepare(raw)
        if len(df):
            df["live_seq"] = np.arange(len(df))
    _cache.update(key=key, df=df, stored=len(df))
    return df


def rows_for_run(db) -> tuple[pd.DataFrame | None, str | None]:
    """Live rows to include in a full run (they stay part of the analysed data until removed by an administrator)."""
    cfg, st = get_source(db), get_state(db)
    if cfg is None or st.cursor is None:
        _cache.update(key=None, df=None, stored=0)
        return None, st.closed_through
    if not live_view(db, cfg):
        return None, st.closed_through  # live off, or a file under test: that file is analysed alone
    engine = connect(cfg)
    try:
        df = _warm(engine, cfg, st)
    except SQLAlchemyError as e:
        raise LiveError(describe(e)) from e
    finally:
        engine.dispose()
    return (df if len(df) else None), st.closed_through


def after_full_run(db, out: dict, rows: pd.DataFrame | None) -> None:
    st = get_state(db)
    st.open_day = out["open_day"] if rows is not None else None
    st.shown = rows is not None
    record_change(st, ["all"])
    _cache["stored"] = 0 if rows is None else len(rows)


def record_change(st: LiveState, topics: list[str], change: dict | None = None) -> None:
    """Bump the data version and log what changed, for the browsers to decide what to re-fetch."""
    st.version = (st.version or 0) + 1
    entries = json.loads(st.changes or "[]")
    c = change or {}
    merchants = c.get("merchants")
    entries.append({"v": st.version, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "topics": topics,
                    "dates": c.get("dates"), "merchants": merchants if merchants and len(merchants) <= 300 else None,
                    "categories": c.get("categories") or None})
    st.changes = json.dumps(entries[-KEEP_CHANGES:])


def _log(db, status: str, trigger: str, t0: float, **values) -> None:
    db.add(LiveFetch(status=status, trigger=trigger, duration_ms=int((time.monotonic() - t0) * 1000), **values))
    db.flush()
    old = db.scalars(select(LiveFetch.id).order_by(LiveFetch.id.desc()).offset(KEEP_FETCHES)).all()
    if old:
        db.execute(sa.delete(LiveFetch).where(LiveFetch.id.in_(old)))


def _file_last(db) -> str | None:
    return db.scalar(select(func.max(Transaction.date)).where(Transaction.source == "file",
                                                              Transaction.period == "monitoring"))


def refresh(trigger: str = "timer") -> dict:
    """Read the new rows, clean, score and store them (see the module docstring). Never raises."""
    if pipeline.is_running() or not pipeline._lock.acquire(blocking=False):
        return {"status": "busy"}
    t0, db = time.monotonic(), SessionLocal()
    try:
        cfg, st = get_source(db), get_state(db)
        if cfg is None or not live_view(db, cfg):
            return {"status": "off"}  # switched off: the bank is not read and the screen is left as it is
        now = datetime.now(timezone.utc)
        st.last_check_at = now
        password = ""
        try:
            password = decrypt(cfg.password_enc) if cfg.driver != "sqlite" else ""
            engine = connect(cfg, password)
            try:
                check_columns(engine, cfg)
                cache = _warm(engine, cfg, st)
                raw, cursor, kind = read_rows(engine, cfg, st.cursor, st.cursor_kind)
            finally:
                engine.dispose()
        except (LiveError, SQLAlchemyError, OSError) as e:
            msg = describe(e, password)
            if msg != st.last_error:
                _log(db, "error", trigger, t0, message=msg)
            st.last_error = msg
            db.commit()
            return {"status": "error", "message": msg}

        new, rejected = prepare(raw)
        if len(new):
            new["live_seq"] = np.arange(len(cache), len(cache) + len(new))
        rows = pd.concat([cache, new], ignore_index=True) if len(new) else cache
        live_last = rows["date"].max() if len(rows) else None
        open_day = pipeline.open_day_for(_file_last(db), live_last, st.closed_through)
        if raw.empty and open_day == st.open_day:
            st.last_error = ""
            db.commit()
            return {"status": "no-change"}

        summary = {"new_tx": 0, "changed_days": 0, "new_anomalies": 0, "topics": []}
        if len(new) or open_day != st.open_day:
            monitoring_path, template_path, label = pipeline.active_source(db)
            out = pipeline.compute(get_settings().raw_dir, monitoring_path, template_path,
                                   live=rows if len(rows) else None, closed_through=st.closed_through)
            from .routers.common import data_bounds
            if out["monitoring_start"] != data_bounds(db)[2]:
                # the analysed period starts earlier (first live rows, or rows older than the file): store everything
                pipeline.store_all(db, out)
                run = PipelineRun(triggered_by="live data", dataset=label, status="success", message="ok",
                                  finished_at=datetime.now(timezone.utc))
                pipeline.set_run_counters(run, out)
                db.add(run)
                tx = out["transactions"]
                summary.update(new_tx=int(((tx["source"] == "live") & (tx["live_seq"] >= _cache["stored"])).sum()),
                               topics=["all"])
            else:
                summary = pipeline.apply_changes(db, out, _cache["stored"])
            open_day = out["open_day"]
        if cursor is not None:
            st.cursor, st.cursor_kind = cursor, kind
        st.rows_total = (st.rows_total or 0) + summary["new_tx"]
        st.rejected_total = (st.rejected_total or 0) + rejected + max(len(new) - summary["new_tx"], 0)
        if len(new):
            st.data_clock = max(filter(None, [st.data_clock, new["transaction_date"].max()]))
            st.last_data_at = now
        st.open_day, st.last_error = open_day, ""
        st.shown = st.shown or len(rows) > 0
        if summary["topics"]:
            record_change(st, summary["topics"], summary)
        _log(db, "ok", trigger, t0, new_rows=summary["new_tx"], rejected=rejected + max(len(new) - summary["new_tx"], 0),
             changed_days=summary["changed_days"], new_anomalies=summary["new_anomalies"],
             message="day closed" if not len(raw) else "")
        db.commit()
        _cache.update(df=rows, stored=len(rows))  # only after the commit: a failed refresh leaves the cache as it was
        return {"status": "ok", **summary}
    except Exception as e:  # the worker must survive anything
        db.rollback()
        log.exception("live refresh failed")
        msg = f"Refresh failed: {type(e).__name__}: {e}"[:400]
        try:
            st = get_state(db)
            st.last_error = msg
            _log(db, "error", trigger, t0, message=msg)
            db.commit()
        except Exception:
            db.rollback()
        return {"status": "error", "message": msg}
    finally:
        db.close()
        pipeline._lock.release()


def reset_state(db, cfg=None) -> None:
    """Forget the rows read so far (they leave the platform at the next full run)."""
    st = get_state(db)
    st.source_key = source_key(cfg) if cfg else ""
    st.cursor, st.start_cursor, st.cursor_kind, st.rows_total, st.rejected_total = None, None, "", 0, 0
    st.data_clock = st.open_day = st.closed_through = None
    st.last_data_at, st.last_error, st.shown = None, "", False
    if cfg is not None:
        cfg.base_dataset_id = None
    _cache.update(key=None, df=None, stored=0)


# ---- On / Off ---------------------------------------------------------------------------------------------------------

def active_dataset_id(db) -> int:
    """Id of the dataset on screen (0 = the official test file)."""
    return db.scalar(select(Dataset.id).where(Dataset.is_active.is_(True)).limit(1)) or 0


def dataset_label(db, dataset_id: int | None) -> str | None:
    if dataset_id is None:
        return None
    ds = db.get(Dataset, dataset_id) if dataset_id else None
    return ds.filename if ds else "official test file"


def live_view(db, cfg) -> bool:
    """True when the feed is on and the data on screen is the one it runs on."""
    if cfg is not None and cfg.enabled and cfg.base_dataset_id is None:
        cfg.base_dataset_id = active_dataset_id(db)  # feed switched on before bases existed: adopt the data on screen
    return bool(cfg and cfg.enabled and (cfg.base_dataset_id or 0) == active_dataset_id(db))


def switch_on(db, cfg: LiveSource) -> bool:
    """Switch the feed on and return to the live view: the data it runs on (activated again if a file was tested in
    the meantime) + every bank row read so far. Return True when a full run is needed to show that view."""
    st = get_state(db)
    active = active_dataset_id(db)
    base = cfg.base_dataset_id
    if base is None or (base and db.get(Dataset, base) is None):  # first start, or the base file was removed
        base = active
    cfg.enabled, cfg.base_dataset_id = True, base
    if base != active:
        db.execute(sa.update(Dataset).values(is_active=False))
        if base:
            db.get(Dataset, base).is_active = True
    has_rows = st.cursor is not None and st.cursor != st.start_cursor
    return base != active or (has_rows and not st.shown)


def switch_off_for_file(db, dataset_id: int) -> bool:
    """A file is loaded or activated for testing: switch the feed off so the file is analysed on its own.
    Return True when the feed was on."""
    cfg = get_source(db)
    if cfg is None or not cfg.enabled or dataset_id == (cfg.base_dataset_id or 0):
        return False
    cfg.enabled = False
    return True


def current_end(cfg) -> tuple[str | None, str]:
    """Cursor of the last row now in the table: reading starts after it (only rows added from now on)."""
    engine = connect(cfg)
    try:
        check_columns(engine, cfg)
        t, _ = _table(cfg)
        with engine.connect() as conn:
            top = conn.execute(select(func.max(t.c[cfg.cursor_column]))).scalar()
    finally:
        engine.dispose()
    return (None, "") if top is None else _cursor_out(top)


def source_summary(cfg, password: str | None = None) -> dict:
    """Connect and describe the table (used by 'Test connection')."""
    engine = connect(cfg, password)
    try:
        check_columns(engine, cfg)
        t, _ = _table(cfg)
        with engine.connect() as conn:
            n, first, last, top = conn.execute(select(func.count(), func.min(t.c.transaction_date),
                                                      func.max(t.c.transaction_date), func.max(t.c[cfg.cursor_column]))).one()
    finally:
        engine.dispose()
    return {"rows": int(n or 0), "first": _text(first), "last": _text(last), "cursor_max": _text(top)}


def status(db) -> dict:
    cfg, st = get_source(db), db.get(LiveState, 1)
    open_count = 0
    if st and st.open_day:
        open_count = db.scalar(select(func.count(Transaction.id)).where(Transaction.date == st.open_day)) or 0
    return {
        "configured": cfg is not None, "enabled": bool(cfg and cfg.enabled),
        "base_dataset": dataset_label(db, cfg.base_dataset_id) if cfg else None,
        "live_rows_shown": bool(st and st.shown),
        "interval_seconds": cfg.interval_seconds if cfg else 30, "busy": worker.busy,
        "next_check_at": worker.next_at if cfg and cfg.enabled else None,
        "version": st.version if st else 0, "changes": json.loads(st.changes or "[]") if st else [],
        "rows_total": st.rows_total if st else 0, "rejected_total": st.rejected_total if st else 0,
        "data_clock": st.data_clock if st else None, "open_day": st.open_day if st else None,
        "open_day_transactions": open_count, "closed_through": st.closed_through if st else None,
        "last_check_at": st.last_check_at if st else None, "last_data_at": st.last_data_at if st else None,
        "last_error": st.last_error if st else "",
        "last_fetch_id": db.scalar(select(func.max(LiveFetch.id))) or 0}


# ---- background worker --------------------------------------------------------------------------------------------

class Worker:
    """One thread: refresh, then wait `interval_seconds` (or until woken by 'Fetch now' / a settings change)."""

    def __init__(self):
        self._wake = threading.Event()
        self._trigger: str | None = None
        self._thread: threading.Thread | None = None
        self.busy = False
        self.next_at: datetime | None = None

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="live-refresh", daemon=True)
            self._thread.start()

    def poke(self, trigger: str = "manual") -> None:
        self._trigger = trigger
        self._wake.set()

    def _loop(self) -> None:
        while True:
            trigger, self._trigger = self._trigger, None
            self._wake.clear()
            interval, enabled = 60, False
            try:
                with SessionLocal() as db:
                    cfg = get_source(db)
                    enabled = bool(cfg and cfg.enabled)
                    interval = min(max(cfg.interval_seconds, MIN_INTERVAL), MAX_INTERVAL) if cfg else 60
                if enabled or trigger:
                    self.busy = True
                    refresh(trigger or "timer")
            except Exception:
                log.exception("live worker")
            finally:
                self.busy = False
            wait = interval if enabled else 60
            self.next_at = datetime.now(timezone.utc) + timedelta(seconds=wait) if enabled else None
            self._wake.wait(wait)


worker = Worker()
