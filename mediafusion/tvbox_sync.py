"""Safe metadata synchronization for saved TVBox configuration URLs."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from mediafusion.models import Source, TVBoxConfig, TVBoxSiteConfig
from mediafusion.tvbox_persistence import fetch_tvbox_document


def _unique_source_name(session: Session, base: str) -> str:
    base = (base or "TVBox source")[:120]
    candidate = base
    suffix = 2
    while session.scalar(select(Source.id).where(Source.name == candidate)) is not None:
        tail = f" ({suffix})"
        candidate = f"{base[:120 - len(tail)]}{tail}"
        suffix += 1
    return candidate


async def sync_config(session: Session, config_id: int, timeout: float = 20) -> dict:
    config = session.get(TVBoxConfig, config_id)
    if config is None:
        raise ValueError("TVBox 配置不存在")
    document = await fetch_tvbox_document(config.config_url, timeout)
    now = datetime.now(timezone.utc)
    config.config_name = document["config_name"]
    existing_rows = session.scalars(
        select(TVBoxSiteConfig).where(TVBoxSiteConfig.config_id == config_id)
    ).all()
    by_key = {row.site_key: row for row in existing_rows}
    for row in existing_rows:
        row.present = False
    created, reused, unsupported, source_ids = [], [], [], []

    for site in document["sites"]:
        row = by_key.get(site["key"])
        if row is None:
            row = TVBoxSiteConfig(config_id=config_id, site_key=site["key"], name=site["name"])
            session.add(row)
        for field in (
            "name", "site_type", "api", "adapter", "supported", "reason",
            "searchable", "quick_search", "filterable", "ext_json", "raw_json",
        ):
            setattr(row, field, site[field])
        row.present = True
        if not site["supported"]:
            row.source_id = None
            unsupported.append({"key": site["key"], "name": site["name"], "reason": site["reason"]})
            continue

        source = session.scalar(select(Source).where(Source.base_url == site["api"]))
        if source is None:
            source = Source(
                name=_unique_source_name(session, site["name"] or site["key"]),
                base_url=site["api"],
                enabled=True,
            )
            session.add(source)
            session.flush()
            created.append({"key": site["key"], "name": site["name"], "source_id": source.id})
        else:
            reused.append({"key": site["key"], "name": site["name"], "source_id": source.id})
        row.source_id = source.id
        source_ids.append(source.id)

    removed = []
    for row in existing_rows:
        if not row.present:
            row.reason = "该站点已从 TVBox 配置中移除；历史资源站和影视记录保留"
            removed.append({"key": row.site_key, "name": row.name, "source_id": row.source_id})
    config.last_sync_at = now
    config.last_sync_status = "success"
    config.last_sync_error = None
    config.next_sync_at = now + timedelta(minutes=config.sync_interval_minutes) if config.sync_enabled else None
    session.commit()
    return {
        "config_id": config_id,
        "config_name": config.config_name,
        "created": created,
        "reused": reused,
        "unsupported": unsupported,
        "removed": removed,
        "source_ids": sorted(set(source_ids)),
        "present_site_count": len(document["sites"]),
    }


def mark_sync_failure(session: Session, config_id: int, error: Exception) -> None:
    config = session.get(TVBoxConfig, config_id)
    if config is None:
        return
    now = datetime.now(timezone.utc)
    config.last_sync_at = now
    config.last_sync_status = "failed"
    config.last_sync_error = str(error)[:2000]
    config.next_sync_at = now + timedelta(minutes=config.sync_interval_minutes) if config.sync_enabled else None
    session.commit()
