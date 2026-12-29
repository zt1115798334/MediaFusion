from pathlib import Path
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from mediafusion.config import get_settings

class Base(DeclarativeBase):
    pass

def build_engine():
    url = get_settings().database_url
    if url.startswith("sqlite:///"):
        path = url.removeprefix("sqlite:///")
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {}, pool_pre_ping=True)

engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

def init_db():
    from mediafusion import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "sqlite":
        columns = {item["name"] for item in inspect(engine).get_columns("media")}
        source_columns = {item["name"] for item in inspect(engine).get_columns("sources")}
        source_additions = {
            "consecutive_failures": "INTEGER NOT NULL DEFAULT 0",
            "health_status": "VARCHAR(20) NOT NULL DEFAULT 'unknown'",
            "last_checked_at": "DATETIME",
            "last_success_at": "DATETIME",
            "last_response_seconds": "FLOAT",
            "last_error": "TEXT",
        }
        tvbox_config_columns = {item["name"] for item in inspect(engine).get_columns("tvbox_configs")}
        tvbox_site_columns = {item["name"] for item in inspect(engine).get_columns("tvbox_site_configs")}
        tvbox_config_additions = {
            "sync_enabled": "BOOLEAN NOT NULL DEFAULT 0",
            "sync_interval_minutes": "INTEGER NOT NULL DEFAULT 360",
            "last_sync_at": "DATETIME",
            "next_sync_at": "DATETIME",
            "last_sync_status": "VARCHAR(20) NOT NULL DEFAULT 'idle'",
            "last_sync_error": "TEXT",
        }
        tvbox_site_additions = {"present": "BOOLEAN NOT NULL DEFAULT 1"}
        additions = {
            "original_title": "VARCHAR(500)", "tagline": "TEXT",
            "director": "VARCHAR(500)", "cast": "TEXT", "genres": "TEXT",
            "production_countries": "TEXT", "runtime": "INTEGER",
            "vote_average": "FLOAT", "vote_count": "INTEGER",
            "enrichment_status": "VARCHAR(20) NOT NULL DEFAULT 'pending'",
            "enrichment_error": "TEXT", "enriched_at": "DATETIME",
        }
        with engine.begin() as connection:
            for name, sql_type in source_additions.items():
                if name not in source_columns:
                    connection.execute(text(f"ALTER TABLE sources ADD COLUMN {name} {sql_type}"))
            for name, sql_type in tvbox_config_additions.items():
                if name not in tvbox_config_columns:
                    connection.execute(text(f"ALTER TABLE tvbox_configs ADD COLUMN {name} {sql_type}"))
            for name, sql_type in tvbox_site_additions.items():
                if name not in tvbox_site_columns:
                    connection.execute(text(f"ALTER TABLE tvbox_site_configs ADD COLUMN {name} {sql_type}"))
            for name, sql_type in additions.items():
                if name not in columns:
                    connection.execute(text(f"ALTER TABLE media ADD COLUMN {name} {sql_type}"))
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_media_enrichment_status ON media (enrichment_status)"
            ))
            connection.execute(text(
                "UPDATE media SET enrichment_status='failed', "
                "enrichment_error='Previous enrichment was interrupted' "
                "WHERE enrichment_status='processing'"
            ))
            connection.execute(text(
                "INSERT OR IGNORE INTO scheduler_config "
                "(id, enabled, interval_minutes, pages_per_source, enrichment_batch_size, last_status) "
                "VALUES (1, 0, 360, 3, 20, 'idle')"
            ))
            connection.execute(text(
                "UPDATE automation_runs SET status='failed', finished_at=CURRENT_TIMESTAMP, "
                "error='Application restarted while this task was running' WHERE status='running'"
            ))
