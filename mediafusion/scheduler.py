import asyncio
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from mediafusion.collector import collect_source
from mediafusion.config import get_settings
from mediafusion.database import SessionLocal
from mediafusion.enrichment import enrich_media
from mediafusion.models import Media, SchedulerConfig, Source

scheduler_lock = asyncio.Lock()
POLL_SECONDS = 10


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


async def run_cycle(trigger: str = "scheduled") -> dict:
    if scheduler_lock.locked():
        return {"status": "busy", "message": "An automation task is already running"}
    async with scheduler_lock:
        with SessionLocal() as session:
            row = _config(session)
            if trigger == "scheduled" and not row.enabled:
                return {"status": "disabled", "message": "Automatic tasks are disabled"}
            row.last_status = "running"
            row.last_error = None
            session.commit()
            pages = row.pages_per_source
            batch_size = row.enrichment_batch_size
            sources = session.scalars(
                select(Source).where(Source.enabled.is_(True)).order_by(Source.id)
            ).all()
            result = {
                "trigger": trigger,
                "sources": 0,
                "source_errors": [],
                "collection": {"pages": 0, "fetched": 0, "created": 0, "linked": 0, "skipped": 0},
                "enrichment": {"processed": 0, "matched": 0, "review": 0, "failed": 0},
            }
            try:
                for source in sources:
                    source_id, source_name = source.id, source.name
                    try:
                        collected = await collect_source(session, source, pages)
                        result["sources"] += 1
                        for key in result["collection"]:
                            result["collection"][key] += collected.get(key, 0)
                    except Exception as exc:
                        session.rollback()
                        result["source_errors"].append({
                            "source_id": source_id,
                            "source": source_name,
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
                row = _config(session)
                row.last_run_at = _now()
                has_errors = bool(result["source_errors"] or result["enrichment"]["failed"])
                row.last_status = "partial" if has_errors else "success"
                row.last_error = "; ".join(
                    item["source"] + ": " + item["error"] for item in result["source_errors"]
                )[:2000] or result["enrichment"].get("skipped")
                row.last_result = json.dumps(result, ensure_ascii=False)
                row.next_run_at = (
                    _now() + timedelta(minutes=row.interval_minutes) if row.enabled else None
                )
                session.commit()
                return {"status": row.last_status, **result}
            except Exception as exc:
                session.rollback()
                row = _config(session)
                row.last_run_at = _now()
                row.last_status = "failed"
                row.last_error = str(exc)[:2000]
                row.next_run_at = (
                    _now() + timedelta(minutes=row.interval_minutes) if row.enabled else None
                )
                session.commit()
                raise


async def scheduler_loop() -> None:
    while True:
        try:
            with SessionLocal() as session:
                row = _config(session)
                due = row.enabled and row.next_run_at is not None and _aware(row.next_run_at) <= _now()
                if row.enabled and row.next_run_at is None:
                    row.next_run_at = _now() + timedelta(minutes=row.interval_minutes)
                    session.commit()
            if due:
                await run_cycle("scheduled")
        except asyncio.CancelledError:
            raise
        except Exception:
            # A transient scheduler error must not terminate the polling loop.
            pass
        await asyncio.sleep(POLL_SECONDS)
