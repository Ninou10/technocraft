"""The platform is about the active data only: when another file becomes active, what belonged to the previous data
(saved reports, operator statuses, acknowledgement clocks) is removed. Same data re-run: nothing removed."""
from sqlalchemy import func, select

from app.db import SessionLocal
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
        db.add(RecommendationAction(item_id="MER-1000-E001", state="DONE", username="t"))
        db.add(RecommendationSeen(item_id="MER-1000-E001"))
        db.flush()

        assert reset_for_new_data(db, current.source_key, current.label) is None      # same data: kept
        assert _count(db, Report) >= 1 and _count(db, RecommendationAction) >= 1

        removed = reset_for_new_data(db, "/elsewhere/new_upload.csv", "new_upload.csv")  # another file: removed
        assert removed is not None and removed["reports"] >= 1 and removed["statuses"] >= 1
        assert _count(db, Report) == 0 and _count(db, RecommendationAction) == 0 and _count(db, RecommendationSeen) == 0
        assert db.get(ActiveData, 1).source_key == "/elsewhere/new_upload.csv"
    finally:
        db.rollback()
        db.close()
