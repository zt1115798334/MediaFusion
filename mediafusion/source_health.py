from datetime import datetime, timezone

from sqlalchemy.orm import Session

from mediafusion.models import Source

AUTO_PAUSE_FAILURES = 5


def record_success(session: Session, source_id: int, elapsed_seconds: float) -> None:
    source = session.get(Source, source_id)
    if source is None:
        return
    now = datetime.now(timezone.utc)
    source.consecutive_failures = 0
    source.health_status = "healthy"
    source.last_checked_at = now
    source.last_success_at = now
    source.last_response_seconds = round(max(0.0, elapsed_seconds), 3)
    source.last_error = None
    session.commit()


def record_failure(session: Session, source_id: int, error: Exception, elapsed_seconds: float) -> None:
    source = session.get(Source, source_id)
    if source is None:
        return
    source.consecutive_failures = (source.consecutive_failures or 0) + 1
    source.health_status = "down" if source.consecutive_failures >= AUTO_PAUSE_FAILURES else "degraded"
    source.last_checked_at = datetime.now(timezone.utc)
    source.last_response_seconds = round(max(0.0, elapsed_seconds), 3)
    source.last_error = str(error)[:1000]
    session.commit()


def reset_health(session: Session, source_id: int) -> bool:
    source = session.get(Source, source_id)
    if source is None:
        return False
    source.consecutive_failures = 0
    source.health_status = "unknown"
    source.last_error = None
    session.commit()
    return True


def health_payload(source: Source) -> dict:
    failures = source.consecutive_failures or 0
    return {
        "source_id": source.id,
        "health_status": source.health_status or "unknown",
        "consecutive_failures": failures,
        "auto_paused": failures >= AUTO_PAUSE_FAILURES,
        "last_checked_at": source.last_checked_at.isoformat() if source.last_checked_at else None,
        "last_success_at": source.last_success_at.isoformat() if source.last_success_at else None,
        "last_response_seconds": source.last_response_seconds,
        "last_error": source.last_error,
    }
