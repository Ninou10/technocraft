"""ORM tables. Card numbers / card tokens are never stored (NFR-02)."""
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16), default="analyst")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    jti: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    family_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    ip: Mapped[str] = mapped_column(String(64))
    success: Mapped[bool] = mapped_column(Boolean)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(64), default="")


class Merchant(Base):
    __tablename__ = "merchants"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    category: Mapped[str] = mapped_column(String(64), index=True)
    first_date: Mapped[str] = mapped_column(String(10))
    last_date: Mapped[str] = mapped_column(String(10))
    # life cycle watch (ai_engine/models/lifecycle.py, info only): CHURN_RISK (N11) / NEW_MERCHANT_PROFILE (N3)
    lifecycle: Mapped[str] = mapped_column(String(24), default="")
    lifecycle_status: Mapped[str] = mapped_column(String(12), default="")
    lifecycle_detail: Mapped[str] = mapped_column(Text, default="")


class Transaction(Base):
    __tablename__ = "transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_id: Mapped[str] = mapped_column(String(16), index=True)
    ts: Mapped[str] = mapped_column(String(19))
    date: Mapped[str] = mapped_column(String(10), index=True)
    hour: Mapped[int] = mapped_column(Integer)
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    amount_valid: Mapped[bool] = mapped_column(Boolean)
    channel: Mapped[str] = mapped_column(String(48), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    category: Mapped[str] = mapped_column(String(64), index=True)
    period: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(8), default="file")  # file = loaded file, live = bank database
    __table_args__ = (Index("ix_tx_merchant_date", "merchant_id", "date"),)


class MerchantDay(Base):
    __tablename__ = "merchant_days"
    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_id: Mapped[str] = mapped_column(String(16), index=True)
    date: Mapped[str] = mapped_column(String(10), index=True)
    category: Mapped[str] = mapped_column(String(64), index=True)
    period: Mapped[str] = mapped_column(String(16))
    is_holiday: Mapped[bool] = mapped_column(Boolean, default=False)
    tx_count: Mapped[int] = mapped_column(Integer)
    n_declined: Mapped[int] = mapped_column(Integer)
    n_cancelled: Mapped[int] = mapped_column(Integer)
    n_refunded: Mapped[int] = mapped_column(Integer)
    value_accepted: Mapped[float] = mapped_column(Float)
    expected_count: Mapped[float | None] = mapped_column(Float, nullable=True)
    declined_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    ref_declined_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    cancelled_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    ref_cancelled_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    refunded_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    ref_refunded_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    amount_median: Mapped[float | None] = mapped_column(Float, nullable=True)
    ref_amount_median: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_gap_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    ref_max_gap_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    reference_source: Mapped[str] = mapped_column(String(24), default="")
    anomaly_score: Mapped[float] = mapped_column(Float)
    is_anomaly: Mapped[bool] = mapped_column(Boolean, index=True)
    anomaly_type: Mapped[str] = mapped_column(String(32), default="NORMAL")
    criticality: Mapped[str] = mapped_column(String(16), default="")
    episode_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    impact_dzd: Mapped[float] = mapped_column(Float, default=0.0)
    explanation: Mapped[str] = mapped_column(Text, default="")
    contributing_factors: Mapped[str] = mapped_column(Text, default="")
    rank_statistical: Mapped[float] = mapped_column(Float, default=0.0)
    rank_logistic: Mapped[float] = mapped_column(Float, default=0.0)
    rank_autoencoder: Mapped[float] = mapped_column(Float, default=0.0)
    ae_top_features: Mapped[str] = mapped_column(String(160), default="")
    failing_channel: Mapped[str] = mapped_column(String(16), default="")
    failing_mode: Mapped[str] = mapped_column(String(16), default="")
    channel_evidence: Mapped[float] = mapped_column(Float, default=0.0)
    channels_used: Mapped[str] = mapped_column(String(48), default="")
    anomaly_subtype: Mapped[str] = mapped_column(String(40), default="")
    # priority score 0-100, computed AFTER detection (ai_engine/models/priority.py); never used to flag a day
    severity_score: Mapped[float] = mapped_column(Float, default=0.0)
    priority_reason: Mapped[str] = mapped_column(String(24), default="")
    priority_drivers: Mapped[str] = mapped_column(String(64), default="")
    catalog_id: Mapped[str] = mapped_column(String(8), default="")       # ID / name in docs/anomaly_types/README.md
    catalog_type: Mapped[str] = mapped_column(String(48), default="")
    trap_checks: Mapped[str] = mapped_column(Text, default="")
    incident_id: Mapped[str] = mapped_column(String(48), default="", index=True)
    diag_cause: Mapped[str] = mapped_column(String(32), default="")        # learned cause (ai_engine/models/diagnosis.py)
    diag_conf: Mapped[float] = mapped_column(Float, default=0.0)
    diag_alt: Mapped[str] = mapped_column(Text, default="")                # json [[cause, p], ...]
    diag_evidence: Mapped[str] = mapped_column(Text, default="")           # json [[feature, value], ...]
    __table_args__ = (UniqueConstraint("merchant_id", "date"),)


class Episode(Base):
    __tablename__ = "episodes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    merchant_id: Mapped[str] = mapped_column(String(16), index=True)
    category: Mapped[str] = mapped_column(String(64), index=True)
    start_date: Mapped[str] = mapped_column(String(10), index=True)
    end_date: Mapped[str] = mapped_column(String(10), index=True)
    n_days: Mapped[int] = mapped_column(Integer)
    anomaly_type: Mapped[str] = mapped_column(String(32), index=True)
    criticality: Mapped[str] = mapped_column(String(16), index=True)
    peak_date: Mapped[str] = mapped_column(String(10))
    peak_score: Mapped[float] = mapped_column(Float)
    impact_dzd: Mapped[float] = mapped_column(Float)
    explanation: Mapped[str] = mapped_column(Text)
    contributing_factors: Mapped[str] = mapped_column(Text, default="")
    network_channel: Mapped[str] = mapped_column(String(48), default="")
    network_merchants: Mapped[int] = mapped_column(Integer, default=0)
    period: Mapped[str] = mapped_column(String(16))
    subtype: Mapped[str] = mapped_column(String(40), default="")
    severity: Mapped[float] = mapped_column(Float, default=0.0)        # priority: highest day score (0-100)
    priority_rank: Mapped[int] = mapped_column(Integer, default=0, index=True)  # position in the priority queue
    priority_reason: Mapped[str] = mapped_column(String(24), default="")
    priority_drivers: Mapped[str] = mapped_column(String(64), default="")
    catalog_id: Mapped[str] = mapped_column(String(8), default="")
    catalog_type: Mapped[str] = mapped_column(String(48), default="")
    recurrence: Mapped[str] = mapped_column(String(20), default="")
    incident_id: Mapped[str] = mapped_column(String(48), default="", index=True)
    trap_checks: Mapped[str] = mapped_column(Text, default="")


class Incident(Base):
    """One row per shared cause (a network failure, or a single merchant's episode), in triage order."""
    __tablename__ = "incidents"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    rank: Mapped[int] = mapped_column(Integer, index=True)
    start_date: Mapped[str] = mapped_column(String(10), index=True)
    end_date: Mapped[str] = mapped_column(String(10), index=True)
    merchants: Mapped[int] = mapped_column(Integer)
    days: Mapped[int] = mapped_column(Integer)
    anomaly_type: Mapped[str] = mapped_column(String(32))
    criticality: Mapped[str] = mapped_column(String(16), index=True)
    severity: Mapped[float] = mapped_column(Float)
    impact_dzd: Mapped[float] = mapped_column(Float)
    root_cause: Mapped[str] = mapped_column(Text, default="")
    catalog_id: Mapped[str] = mapped_column(String(8), default="")
    first_action: Mapped[str] = mapped_column(Text, default="")
    merchant_ids: Mapped[str] = mapped_column(Text, default="")
    period: Mapped[str] = mapped_column(String(16))


class RuleAlert(Base):
    """Business rules beside the engine (never part of y_pred_anomalies.csv)."""
    __tablename__ = "rule_alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_id: Mapped[str] = mapped_column(String(16), index=True)
    date: Mapped[str] = mapped_column(String(10), index=True)
    rule: Mapped[str] = mapped_column(String(32), index=True)
    n: Mapped[int] = mapped_column(Integer)
    criticality: Mapped[str] = mapped_column(String(16))
    severity: Mapped[float] = mapped_column(Float, default=0.0)   # contactless / food rule anomalies: 0-100 priority
    catalog_id: Mapped[str] = mapped_column(String(8), default="")
    catalog_type: Mapped[str] = mapped_column(String(48), default="")
    detail: Mapped[str] = mapped_column(Text, default="")


class NetworkFinding(Base):
    """A rule that fires on most of the network is reported once, here."""
    __tablename__ = "network_findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    rule: Mapped[str] = mapped_column(String(32))
    share: Mapped[float] = mapped_column(Float)
    payments: Mapped[int] = mapped_column(Integer)
    merchants: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)


class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(String(500))
    uploaded_by: Mapped[str] = mapped_column(String(64))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    rows: Mapped[int] = mapped_column(Integer)
    merchants: Mapped[int] = mapped_column(Integer)
    date_min: Mapped[str] = mapped_column(String(10))
    date_max: Mapped[str] = mapped_column(String(10))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    scope: Mapped[str] = mapped_column(Text)
    dataset: Mapped[str] = mapped_column(String(255))
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    content: Mapped[str] = mapped_column(Text)


class LiveSource(Base):
    """The bank database the platform reads new transactions from (one row). The password is encrypted."""
    __tablename__ = "live_source"
    id: Mapped[int] = mapped_column(primary_key=True)
    driver: Mapped[str] = mapped_column(String(16), default="sqlite")
    sqlite_path: Mapped[str] = mapped_column(String(500), default="")
    host: Mapped[str] = mapped_column(String(255), default="")
    port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    database: Mapped[str] = mapped_column(String(128), default="")
    username: Mapped[str] = mapped_column(String(128), default="")
    password_enc: Mapped[str] = mapped_column(Text, default="")
    table_name: Mapped[str] = mapped_column(String(130), default="transactions")
    cursor_column: Mapped[str] = mapped_column(String(63), default="id")
    interval_seconds: Mapped[int] = mapped_column(Integer, default=30)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # the data the feed runs on (dataset id, 0 = official test file): switching live back on returns to it
    base_dataset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LiveState(Base):
    """Progress of the real-time feed (one row): read position, counters, open day and the data version log."""
    __tablename__ = "live_state"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_key: Mapped[str] = mapped_column(String(64), default="")
    cursor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    start_cursor: Mapped[str | None] = mapped_column(String(64), nullable=True)  # rows up to it are never read
    cursor_kind: Mapped[str] = mapped_column(String(8), default="")
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    rejected_total: Mapped[int] = mapped_column(Integer, default=0)
    shown: Mapped[bool] = mapped_column(Boolean, default=False)  # the live rows are part of the data on screen
    data_clock: Mapped[str | None] = mapped_column(String(19), nullable=True)
    open_day: Mapped[str | None] = mapped_column(String(10), nullable=True)
    closed_through: Mapped[str | None] = mapped_column(String(10), nullable=True)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_data_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=0)
    changes: Mapped[str] = mapped_column(Text, default="[]")


class LiveFetch(Base):
    """One refresh of the real-time feed that brought data, closed a day or failed."""
    __tablename__ = "live_fetches"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    status: Mapped[str] = mapped_column(String(8))
    trigger: Mapped[str] = mapped_column(String(16), default="timer")
    new_rows: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)
    changed_days: Mapped[int] = mapped_column(Integer, default=0)
    new_anomalies: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")


class RecommendationAction(Base):
    """What an operator did on a recommendation (E3 operator loop). Append-only, outside the pipeline's tables: kept
    across re-runs and live refreshes; never changes merchant-days, scores or episodes."""
    __tablename__ = "recommendation_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[str] = mapped_column(String(64), index=True)
    state: Mapped[str] = mapped_column(String(16))
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    note: Mapped[str] = mapped_column(Text, default="")
    cause: Mapped[str] = mapped_column(String(32), default="")      # diagnosis shown when the operator acted
    action_id: Mapped[str] = mapped_column(String(8), default="")   # suggested action shown (feedback learning)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)  # previous data: kept for audit + learning, not shown


class RecommendationSeen(Base):
    """When a queue item first appeared (wall clock, set by the pipeline): starts the acknowledgement deadline."""
    __tablename__ = "recommendation_seen"
    item_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ActiveData(Base):
    """Which data the platform shows (one row). When it changes, what belongs to the previous data is removed
    (pipeline.reset_for_new_data): the platform is always about the active data only."""
    __tablename__ = "active_data"
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    source_key: Mapped[str] = mapped_column(String(500))
    label: Mapped[str] = mapped_column(String(255), default="")
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PriorityFeedback(Base):
    """An operator's answer on an anomaly's priority (worth less / about right / worth more), with the type and the
    factors that drove its score at that moment: replayed by app/feedback.py to re-adjust the scoring weights."""
    __tablename__ = "priority_feedback"
    id: Mapped[int] = mapped_column(primary_key=True)
    episode_id: Mapped[str] = mapped_column(String(32), index=True)
    anomaly_type: Mapped[str] = mapped_column(String(32), index=True)
    drivers: Mapped[str] = mapped_column(String(64), default="")
    verdict: Mapped[str] = mapped_column(String(8))
    score: Mapped[float] = mapped_column(Float, default=0.0)
    username: Mapped[str] = mapped_column(String(64), default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running")
    triggered_by: Mapped[str] = mapped_column(String(64), default="system")
    n_transactions: Mapped[int] = mapped_column(Integer, default=0)
    n_merchant_days: Mapped[int] = mapped_column(Integer, default=0)
    n_anomaly_days: Mapped[int] = mapped_column(Integer, default=0)
    n_episodes: Mapped[int] = mapped_column(Integer, default=0)
    monitoring_start: Mapped[str | None] = mapped_column(String(10), nullable=True)
    dataset: Mapped[str] = mapped_column(String(255), default="official test file")
    message: Mapped[str] = mapped_column(Text, default="")
