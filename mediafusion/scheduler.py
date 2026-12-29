import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from mediafusion.collector import collect_source
from mediafusion.config import get_settings
from mediafusion.database import SessionLocal
from mediafusion.enrichment import enrich_media
from mediafusion.models import AutomationRun, Media, SchedulerConfig, Source, TVBoxConfig
from mediafusion.tvbox_sync import sync_config, mark_sync_failure
from mediafusion.source_health import AUTO_PAUSE_FAILURES, record_failure, record_success

scheduler_lock = asyncio.Lock()
POLL_SECONDS = 10
SOURCE_MAX_ATTEMPTS = 3


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _config(session: Session) -> SchedulerConfig:
    row = session.get(SchedulerConfig, 1)
    if row is None:
        row = SchedulerConfig(id=1)
        session.add(row)
        session.commit()
        session.refresh(row)
    return row


def schedule_payload(session: Session) -> dict:
    row = _config(session)
    return {
        "enabled": row.enabled,
        "interval_minutes": row.interval_minutes,
        "pages_per_source": row.pages_per_source,
        "enrichment_batch_size": row.enrichment_batch_size,
        "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None,
        "next_run_at": row.next_run_at.isoformat() if row.next_run_at else None,
        "last_status": row.last_status,
        "last_error": row.last_error,
        "last_result": json.loads(row.last_result) if row.last_result else None,
    }


def run_payload(row: AutomationRun) -> dict:
    return {
        "id": row.id,
        "trigger": row.trigger,
        "status": row.status,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "duration_seconds": row.duration_seconds,
        "summary": json.loads(row.summary_json) if row.summary_json else None,
        "error": row.error,
    }


def list_runs(session: Session, limit: int = 20) -> list[dict]:
    rows = session.scalars(
        select(AutomationRun)
        .order_by(AutomationRun.started_at.desc(), AutomationRun.id.desc())
        .limit(limit)
    ).all()
    return [run_payload(row) for row in rows]


def update_schedule(values: dict) -> dict:
    with SessionLocal() as session:
        row = _config(session)
        was_enabled = row.enabled
        old_interval = row.interval_minutes
        for key in ("enabled", "interval_minutes", "pages_per_source", "enrichment_batch_size"):
            if key in values:
                setattr(row, key, values[key])
        if not row.enabled:
            row.next_run_at = None
        elif not was_enabled or old_interval != row.interval_minutes or row.next_run_at is None:
            row.next_run_at = _now() + timedelta(minutes=row.interval_minutes)
        session.commit()
        return schedule_payload(session)


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return False


async def _collect_with_retry(session: Session, source: Source, pages: int) -> tuple[dict, int]:
    last_error: Exception | None = None
    for attempt in range(1, SOURCE_MAX_ATTEMPTS + 1):
        try:
            return await collect_source(session, source, pages), attempt
        except Exception as exc:
            session.rollback()
            last_error = exc
            if attempt >= SOURCE_MAX_ATTEMPTS or not _retryable(exc):
                break
            await asyncio.sleep(2 ** (attempt - 1))
    assert last_error is not None
    raise last_error


def _eligible_source_query(source_ids: list[int] | None = None):
    query = select(Source).where(
        Source.enabled.is_(True),
        Source.consecutive_failures < AUTO_PAUSE_FAILURES,
    )
    if source_ids is not None:
        query = query.where(Source.id.in_(source_ids))
    return query.order_by(Source.id)


async def run_cycle(
    trigger: str = "scheduled",
    source_ids: list[int] | None = None,
    pages_override: int | None = None,
) -> dict:
    if scheduler_lock.locked():
        return {"status": "busy", "message": "An automation task is already running"}
    async with scheduler_lock:
        with SessionLocal() as session:
            config = _config(session)
            if trigger == "scheduled" and not config.enabled:
                return {"status": "disabled", "message": "Automatic tasks are disabled"}
            started = _now()
            started_clock = time.monotonic()
            run = AutomationRun(trigger=trigger, status="running", started_at=started)
            session.add(run)
            session.commit()
            run_id = run.id
            config.last_status = "running"
            config.last_error = None
            session.commit()
            pages = max(1, min(pages_override or config.pages_per_source, 100))
            batch_size = config.enrichment_batch_size
            sources = session.scalars(_eligible_source_query(source_ids)).all()
            result = {
                "trigger": trigger,
                "sources": 0,
                "auto_paused_sources": 0,
                "source_errors": [],
                "source_attempts": [],
                "collection": {"pages": 0, "fetched": 0, "created": 0, "linked": 0, "skipped": 0},
                "enrichment": {"processed": 0, "matched": 0, "review": 0, "failed": 0},
            }
            result["auto_paused_sources"] = session.scalar(
                select(__import__("sqlalchemy").func.count(Source.id)).where(
                    Source.enabled.is_(True), Source.consecutive_failures >= AUTO_PAUSE_FAILURES
                )
            ) or 0
            try:
                for source in sources:
                    source_id, source_name = source.id, source.name
                    source_started = time.monotonic()
                    try:
                        collected, attempts = await _collect_with_retry(session, source, pages)
                        record_success(session, source_id, time.monotonic() - source_started)
                        result["sources"] += 1
                        for key in result["collection"]:
                            result["collection"][key] += collected.get(key, 0)
                        result["source_attempts"].append({
                            "source_id": source_id, "source": source_name,
                            "attempts": attempts, "status": "success",
                        })
                    except Exception as exc:
                        session.rollback()
                        record_failure(session, source_id, exc, time.monotonic() - source_started)
                        result["source_errors"].append({
                            "source_id": source_id, "source": source_name,
                            "attempts": SOURCE_MAX_ATTEMPTS if _retryable(exc) else 1,
                            "error": str(exc)[:500],
                        })
                if get_settings().tmdb_api_key:
                    pending = session.scalars(
                        select(Media).where(
                            Media.tmdb_id.is_(None),
                            Media.enrichment_status.in_(["pending", "failed"]),
                        ).order_by(Media.id).limit(batch_size)
                    ).all()
                    for media in pending:
                        media_id, media_title = media.id, media.title
                        try:
                            enriched = await enrich_media(session, media)
                            result["enrichment"]["processed"] += 1
                            key = enriched.status if enriched.status in ("matched", "review") else "failed"
                            result["enrichment"][key] += 1
                        except Exception as exc:
                            session.rollback()
                            result["enrichment"]["processed"] += 1
                            result["enrichment"]["failed"] += 1
                            result.setdefault("enrichment_errors", []).append({
                                "media_id": media_id, "title": media_title, "error": str(exc)[:300],
                            })
                else:
                    result["enrichment"]["skipped"] = "TMDB_API_KEY is not configured"

                finished = _now()
                has_errors = bool(result["source_errors"] or result["enrichment"]["failed"])
                status = "partial" if has_errors else "success"
                error_text = "; ".join(
                    item["source"] + ": " + item["error"] for item in result["source_errors"]
                )[:2000]
                config = _config(session)
                config.last_run_at = finished
                config.last_status = status
                config.last_error = error_text or result["enrichment"].get("skipped")
                config.last_result = json.dumps(result, ensure_ascii=False)
                config.next_run_at = (
                    finished + timedelta(minutes=config.interval_minutes) if config.enabled else None
                )
                run = session.get(AutomationRun, run_id)
                run.status = status
                run.finished_at = finished
                run.duration_seconds = round(time.monotonic() - started_clock, 2)
                run.summary_json = json.dumps(result, ensure_ascii=False)
                run.error = error_text or None
                session.commit()
                return {"status": status, "run_id": run_id, **result}
            except Exception as exc:
                session.rollback()
                finished = _now()
                config = _config(session)
                config.last_run_at = finished
                config.last_status = "failed"
                config.last_error = str(exc)[:2000]
                config.next_run_at = (
                    finished + timedelta(minutes=config.interval_minutes) if config.enabled else None
                )
                run = session.get(AutomationRun, run_id)
                if run:
                    run.status = "failed"
                    run.finished_at = finished
                    run.duration_seconds = round(time.monotonic() - started_clock, 2)
                    run.error = str(exc)[:2000]
                session.commit()
                raise


async def scheduler_loop() -> None:
    while True:
        try:
            with SessionLocal() as session:
                config = _config(session)
                due = (
                    config.enabled
                    and config.next_run_at is not None
                    and _aware(config.next_run_at) <= _now()
                )
                if config.enabled and config.next_run_at is None:
                    config.next_run_at = _now() + timedelta(minutes=config.interval_minutes)
                    session.commit()
            if due:
                await run_cycle("scheduled")
            if not scheduler_lock.locked():
                with SessionLocal() as session:
                    now = _now()
                    config_ids = session.scalars(select(TVBoxConfig.id).where(
                        TVBoxConfig.sync_enabled.is_(True),
                        TVBoxConfig.next_sync_at.is_not(None),
                        TVBoxConfig.next_sync_at <= now,
                    ).order_by(TVBoxConfig.id)).all()
                for config_id in config_ids:
                    if scheduler_lock.locked():
                        break
                    try:
                        async with scheduler_lock:
                            with SessionLocal() as session:
                                result = await sync_config(
                                    session, config_id, get_settings().http_timeout_seconds
                                )
                        if result["source_ids"]:
                            await run_cycle("tvbox_sync", source_ids=result["source_ids"])
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        with SessionLocal() as session:
                            mark_sync_failure(session, config_id, exc)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        await asyncio.sleep(POLL_SECONDS)
