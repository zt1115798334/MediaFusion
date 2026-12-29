import asyncio
from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from mediafusion import scheduler
from mediafusion.database import Base
from mediafusion.models import SchedulerConfig, Source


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



def test_eligible_source_query_scopes_to_imported_source_ids(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'source-scope.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as session:
        session.add_all([
            Source(name="one", base_url="https://one.example/api"),
            Source(name="two", base_url="https://two.example/api"),
        ])
        session.commit()
        rows = session.scalars(scheduler._eligible_source_query([1])).all()
        assert [row.name for row in rows] == ["one"]
        assert session.scalars(scheduler._eligible_source_query([])).all() == []
    engine.dispose()


def test_run_cycle_rejects_overlapping_execution():
    async def hold_lock():
        async with scheduler.scheduler_lock:
            result = await scheduler.run_cycle("manual")
            assert result["status"] == "busy"

    asyncio.run(hold_lock())


def test_transient_source_error_retries_three_times(monkeypatch):
    calls = {"count": 0}

    async def flaky_collect(session, source, pages):
        calls["count"] += 1
        if calls["count"] < 3:
            raise __import__("httpx").ConnectError("temporary network issue")
        return {"pages": 2, "created": 1}

    async def no_wait(_seconds):
        return None

    class FakeSession:
        def rollback(self):
            pass

    monkeypatch.setattr(scheduler, "collect_source", flaky_collect)
    monkeypatch.setattr(scheduler.asyncio, "sleep", no_wait)
    import asyncio

    result, attempts = asyncio.run(
        scheduler._collect_with_retry(FakeSession(), object(), 2)
    )
    assert attempts == 3
    assert result["created"] == 1
    assert calls["count"] == 3


def test_non_transient_source_error_is_not_retried(monkeypatch):
    calls = {"count": 0}

    async def invalid_payload(session, source, pages):
        calls["count"] += 1
        raise ValueError("invalid source payload")

    class FakeSession:
        def rollback(self):
            pass

    monkeypatch.setattr(scheduler, "collect_source", invalid_payload)
    import asyncio
    import pytest

    with pytest.raises(ValueError, match="invalid source payload"):
        asyncio.run(scheduler._collect_with_retry(FakeSession(), object(), 2))
    assert calls["count"] == 1
