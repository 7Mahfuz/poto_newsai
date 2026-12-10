from datetime import datetime, timedelta, timezone

from app.models import PipelineRun
from app.services.pipeline import auto_run_due

HOUR = timedelta(hours=1)


def _run(db, minutes_ago: int, trigger: str = "cron") -> None:
    started = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    db.add(PipelineRun(trigger=trigger, status="success", started_at=started, stats={}, errors=[]))
    db.commit()


def test_due_when_never_run(db):
    assert auto_run_due(db, HOUR)


def test_not_due_when_any_run_started_this_hour(db):
    _run(db, 20, trigger="cron")  # the GitHub Action already ran: don't run again
    assert not auto_run_due(db, HOUR)


def test_due_once_the_last_run_is_an_hour_old(db):
    _run(db, 61, trigger="auto")
    assert auto_run_due(db, HOUR)
