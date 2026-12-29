import asyncio
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from mediafusion import scheduler
from mediafusion.database import Base
from mediafusion.models import SchedulerConfig


def _session_factory(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'scheduler.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(scheduler, "SessionLocal", factory)
    return engine, factory


def test_schedule_defaults_and_update(tmp_path, monkeypatch):
    engine, factory = _session_factory(tmp_path, monkeypatch)
    with factory() as session:
        session.add(SchedulerConfig(id=1))
        session.commit()
        payload = scheduler.schedule_payload(session)
    assert payload["enabled"] is False
    assert payload["interval_minutes"] == 360

    updated = scheduler.update_schedule({
        "enabled": True,
        "interval_minutes": 180,
        "pages_per_source": 5,
    })
    assert updated["enabled"] is True
    assert updated["interval_minutes"] == 180
    assert updated["pages_per_source"] == 5
    assert updated["next_run_at"] is not None
    engine.dispose()


def test_schedule_disable_clears_next_run(tmp_path, monkeypatch):
    engine, factory = _session_factory(tmp_path, monkeypatch)
    with factory() as session:
        session.add(SchedulerConfig(
            id=1, enabled=True, next_run_at=datetime.now(timezone.utc)
        ))
        session.commit()
    payload = scheduler.update_schedule({"enabled": False})
    assert payload["enabled"] is False
    assert payload["next_run_at"] is None
    engine.dispose()


def test_run_cycle_rejects_overlapping_execution():
    async def hold_lock():
        async with scheduler.scheduler_lock:
            result = await scheduler.run_cycle("manual")
            assert result["status"] == "busy"

    asyncio.run(hold_lock())
