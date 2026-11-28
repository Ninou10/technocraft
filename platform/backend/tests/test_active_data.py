"""The platform is about the active data only: when another file becomes active, what belonged to the previous data
(saved reports, acknowledgement clocks) is removed and the operator statuses are archived: no longer shown, still in
the audit of who did what and still used by the learned action choice. Same data re-run: nothing removed."""
from sqlalchemy import func, select

from app.db import SessionLocal
from app import ops_loop, smart_recs
from app.models import ActiveData, RecommendationAction, RecommendationSeen, Report
from app.pipeline import reset_for_new_data


def _count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_reset_only_when_the_active_data_changes(app):
    db = SessionLocal()
    try:
        db.begin_nested()                          # rolled back at the end: the shared test database is untouched
        current = db.get(ActiveData, 1)
        assert current is not None                 # set by the pipeline run of the test session
        db.add(Report(kind="cluster", title="old report", dataset="old", created_by="t", scope="{}", content="{}"))
        db.add(RecommendationAction(item_id="MER-1000-E001", state="DONE", username="t", cause="merchant_offline",
                                    action_id="D01"))
        db.add(RecommendationSeen(item_id="MER-1000-E001"))
        db.flush()

        assert reset_for_new_data(db, current.source_key, current.label) is None      # same data: kept
        assert _count(db, Report) >= 1 and _count(db, RecommendationAction) >= 1

        removed = reset_for_new_data(db, "/elsewhere/new_upload.csv", "new_upload.csv")  # another file: removed
        assert removed is not None and removed["reports"] >= 1 and removed["statuses"] >= 1
        assert _count(db, Report) == 0 and _count(db, RecommendationSeen) == 0
        assert ops_loop.history(db, ["MER-1000-E001"]) == {}                 # the old status is not shown any more
        kept = db.scalars(select(RecommendationAction).where(RecommendationAction.item_id == "MER-1000-E001")).all()
        assert kept and all(a.archived for a in kept)                        # but kept for the audit of who did what
        assert smart_recs.action_stats(db)[("merchant_offline", "D01")][0] >= 1   # and the learning still counts it
        assert db.get(ActiveData, 1).source_key == "/elsewhere/new_upload.csv"
    finally:
        db.rollback()
        db.close()
