from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from mediafusion.database import Base
from mediafusion.models import Source
from mediafusion.source_health import (
    AUTO_PAUSE_FAILURES,
    health_payload,
    record_failure,
    record_success,
    reset_health,
)


def test_source_health_degrades_and_auto_pauses(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'health.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        source = Source(name="test", base_url="https://example.com")
        session.add(source)
        session.commit()
        source_id = source.id
        for _ in range(AUTO_PAUSE_FAILURES):
            record_failure(session, source_id, RuntimeError("upstream unavailable"), 1.25)
        payload = health_payload(session.get(Source, source_id))
        assert payload["health_status"] == "down"
        assert payload["auto_paused"] is True
        assert payload["consecutive_failures"] == AUTO_PAUSE_FAILURES
        assert payload["last_error"] == "upstream unavailable"
        assert reset_health(session, source_id) is True
        payload = health_payload(session.get(Source, source_id))
        assert payload["health_status"] == "unknown"
        assert payload["auto_paused"] is False
        record_success(session, source_id, 0.42)
        payload = health_payload(session.get(Source, source_id))
        assert payload["health_status"] == "healthy"
        assert payload["consecutive_failures"] == 0
        assert payload["last_success_at"] is not None
        assert payload["last_response_seconds"] == 0.42
    engine.dispose()
