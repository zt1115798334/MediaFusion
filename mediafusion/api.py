from fastapi import APIRouter, Depends, HTTPException, Query
import time
from datetime import datetime, timedelta, timezone
from mediafusion.artwork import ArtworkCache
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from mediafusion.collector import collect_source
from mediafusion.config import get_settings
from mediafusion.database import SessionLocal
from mediafusion.enrichment import accept_candidate, enrich_batch, enrich_media
from mediafusion.seasons import refresh_season_episodes
from mediafusion.models import EnrichmentCandidate, Episode, Media, Season, Source, SourceItem, TVBoxConfig, TVBoxSiteConfig
from mediafusion.schemas import (CandidateRead, EpisodeRead, MediaDetailRead, MediaRead, SeasonRead, SourceCreate, SourceRead, ScheduleUpdate, TVBoxConfigRequest, TVBoxSyncSettings)
from mediafusion.scheduler import list_runs, run_cycle, schedule_payload, scheduler_lock, update_schedule
from mediafusion.source_health import AUTO_PAUSE_FAILURES, health_payload, record_failure, record_success, reset_health
from mediafusion.tvbox_persistence import fetch_tvbox_document
from mediafusion.tvbox_sync import sync_config, mark_sync_failure

router = APIRouter()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

@router.get("/automation")
def get_automation(db: Session = Depends(get_db)):
    return schedule_payload(db)

@router.get("/automation/runs")
def get_automation_runs(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    return list_runs(db, limit)

@router.put("/automation")
def put_automation(payload: ScheduleUpdate):
    values = payload.model_dump(exclude_unset=True, exclude_none=True)
    if not values:
        raise HTTPException(400, "At least one setting must be provided")
    return update_schedule(values)

@router.post("/automation/run")
async def run_automation_now():
    try:
        result = await run_cycle("manual")
        if result.get("status") == "busy":
            raise HTTPException(409, result["message"])
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Automation task failed: {exc}") from exc


@router.post("/sources/tvbox-config/preview")
async def preview_tvbox_config(payload: TVBoxConfigRequest):
    try:
        document = await fetch_tvbox_document(str(payload.config_url), get_settings().http_timeout_seconds)
        sites = document["sites"]
        supported = sum(1 for site in sites if site["supported"])
        return {
            "config_name": document["config_name"],
            "site_count": len(sites),
            "supported_count": supported,
            "unsupported_count": len(sites) - supported,
            "sites": sites,
        }
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"读取 TVBox 配置失败：{exc}") from exc


@router.post("/sources/tvbox-config/import")
async def import_tvbox_config(payload: TVBoxConfigRequest, db: Session = Depends(get_db)):
    try:
        document = await fetch_tvbox_document(str(payload.config_url), get_settings().http_timeout_seconds)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"读取 TVBox 配置失败：{exc}") from exc

    selected = set(payload.site_keys or [])
    candidates = [site for site in document["sites"] if site["supported"] and (not selected or site["key"] in selected)]
    config = db.scalar(select(TVBoxConfig).where(TVBoxConfig.config_url == str(payload.config_url)))
    if config is None:
        config = TVBoxConfig(config_url=str(payload.config_url))
        db.add(config)
    config.config_name = document["config_name"]
    db.flush()

    created, skipped, source_ids = [], [], []
    for site in document["sites"]:
        site_row = db.scalar(select(TVBoxSiteConfig).where(
            TVBoxSiteConfig.config_id == config.id,
            TVBoxSiteConfig.site_key == site["key"],
        ))
        if site_row is None:
            site_row = TVBoxSiteConfig(config_id=config.id, site_key=site["key"], name=site["name"])
            db.add(site_row)
        for field in (
            "name", "site_type", "api", "adapter", "supported", "reason",
            "searchable", "quick_search", "filterable", "ext_json", "raw_json",
        ):
            setattr(site_row, field, site[field])

        if site not in candidates:
            if not site["supported"]:
                site_row.source_id = None
            continue

        # Reuse an existing source by exact API URL first. A name collision with
        # a different API must not silently attach the wrong catalog endpoint.
        existing = db.scalar(select(Source).where(Source.base_url == site["api"]))
        if existing:
            site_row.source_id = existing.id
            source_ids.append(existing.id)
            skipped.append({
                "key": site["key"], "name": site["name"],
                "reason": "已存在，复用现有资源站",
                "source_id": existing.id,
            })
            continue

        base_name = site["name"][:120] or site["key"][:120]
        source_name = base_name
        suffix = 2
        while db.scalar(select(Source.id).where(Source.name == source_name)) is not None:
            tail = f" ({suffix})"
            source_name = f"{base_name[:120-len(tail)]}{tail}"
            suffix += 1
        row = Source(name=source_name, base_url=site["api"], enabled=True)
        db.add(row)
        db.flush()
        site_row.source_id = row.id
        source_ids.append(row.id)
        created.append({
            "key": site["key"], "name": site["name"],
            "base_url": site["api"], "source_id": row.id,
        })

    db.commit()
    execution = await run_cycle(
        "tvbox_import", source_ids=sorted(set(source_ids)), pages_override=100
    )
    return {
        "config_id": config.id,
        "config_name": config.config_name,
        "stored_site_count": len(document["sites"]),
        "created": created,
        "skipped": skipped,
        "unsupported": [
            {"key": site["key"], "name": site["name"], "reason": site["reason"]}
            for site in document["sites"] if not site["supported"]
        ],
        "execution": execution,
        "note": "配置元数据已保存；所选标准 CMS JSON 站点已创建或复用，并立即启动目录采集和一轮 TMDB 待处理刮削。Spider/脚本站点不执行。",
    }


@router.get("/sources/tvbox-configs")
def list_tvbox_configs(db: Session = Depends(get_db)):
    configs = db.scalars(select(TVBoxConfig).options(selectinload(TVBoxConfig.sites)).order_by(
        TVBoxConfig.id.desc()
    )).all()
    return [{
        "id": config.id,
        "config_url": config.config_url,
        "config_name": config.config_name,
        "sync_enabled": config.sync_enabled,
        "sync_interval_minutes": config.sync_interval_minutes,
        "last_sync_at": config.last_sync_at.isoformat() if config.last_sync_at else None,
        "next_sync_at": config.next_sync_at.isoformat() if config.next_sync_at else None,
        "last_sync_status": config.last_sync_status,
        "last_sync_error": config.last_sync_error,
        "sites": [{
            "id": site.id,
            "site_key": site.site_key,
            "name": site.name,
            "site_type": site.site_type,
            "api": site.api,
            "adapter": site.adapter,
            "supported": site.supported,
            "present": site.present,
            "reason": site.reason,
            "searchable": site.searchable,
            "quick_search": site.quick_search,
            "filterable": site.filterable,
            "ext": site.ext_json,
            "source_id": site.source_id,
            "raw_config": site.raw_json,
        } for site in config.sites],
    } for config in configs]


@router.put("/sources/tvbox-configs/{config_id}/sync-settings")
def update_tvbox_sync_settings(config_id: int, payload: TVBoxSyncSettings, db: Session = Depends(get_db)):
    config = db.get(TVBoxConfig, config_id)
    if config is None:
        raise HTTPException(404, "TVBox 配置不存在")
    config.sync_enabled = payload.enabled
    config.sync_interval_minutes = payload.interval_minutes
    config.next_sync_at = (
        datetime.now(timezone.utc) + timedelta(minutes=config.sync_interval_minutes)
        if config.sync_enabled else None
    )
    db.commit()
    return {
        "config_id": config.id,
        "sync_enabled": config.sync_enabled,
        "sync_interval_minutes": config.sync_interval_minutes,
        "next_sync_at": config.next_sync_at.isoformat() if config.next_sync_at else None,
    }


@router.post("/sources/tvbox-configs/{config_id}/sync")
async def sync_tvbox_config_now(config_id: int, db: Session = Depends(get_db)):
    if scheduler_lock.locked():
        raise HTTPException(409, "当前已有采集任务运行，请稍后重试")
    try:
        async with scheduler_lock:
            result = await sync_config(db, config_id, get_settings().http_timeout_seconds)
        execution = await run_cycle("tvbox_sync", source_ids=result["source_ids"])
        result["execution"] = execution
        return result
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except Exception as exc:
        db.rollback()
        mark_sync_failure(db, config_id, exc)
        raise HTTPException(502, f"同步 TVBox 配置失败：{exc}") from exc


@router.get("/sources", response_model=list[SourceRead])
def list_sources(db: Session = Depends(get_db)):
    return db.scalars(select(Source).order_by(Source.id)).all()

@router.get("/sources/health")
def list_source_health(db: Session = Depends(get_db)):
    rows = db.scalars(select(Source).order_by(Source.id)).all()
    return [health_payload(row) for row in rows]

@router.post("/sources/{source_id}/health/reset")
def reset_source_health(source_id: int, db: Session = Depends(get_db)):
    if not reset_health(db, source_id):
        raise HTTPException(404, "Source not found")
    return {"status": "reset", "source_id": source_id}

@router.post("/sources", response_model=SourceRead, status_code=201)
def create_source(payload: SourceCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Source).where(Source.name == payload.name)):
        raise HTTPException(409, "A source with this name already exists")
    row = Source(name=payload.name, base_url=str(payload.base_url), enabled=payload.enabled)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row

@router.delete("/sources/{source_id}", status_code=204)
def delete_source(source_id: int, db: Session = Depends(get_db)):
    row = db.get(Source, source_id)
    if not row:
        raise HTTPException(404, "Source not found")
    db.delete(row)
    db.commit()

@router.post("/sources/{source_id}/collect")
async def collect(source_id: int, pages: int = Query(1, ge=1, le=100),
                  db: Session = Depends(get_db)):
    row = db.get(Source, source_id)
    if not row:
        raise HTTPException(404, "Source not found")
    if not row.enabled:
        raise HTTPException(409, "Source is disabled")
    if (row.consecutive_failures or 0) >= AUTO_PAUSE_FAILURES:
        raise HTTPException(409, "Source is automatically paused after repeated failures. Reset health to retry.")
    if scheduler_lock.locked():
        raise HTTPException(409, "An automation task is already running")
    try:
        async with scheduler_lock:
            started = time.monotonic()
            try:
                result = await collect_source(db, row, pages)
                record_success(db, source_id, time.monotonic() - started)
                return result
            except Exception as exc:
                db.rollback()
                record_failure(db, source_id, exc, time.monotonic() - started)
                raise
    except Exception as exc:
        raise HTTPException(502, f"Catalog collection failed: {exc}") from exc

@router.get("/media", response_model=list[MediaRead])
def list_media(q: str | None = None, media_type: str | None = None,
               enrichment_status: str | None = None,
               limit: int = Query(60, ge=1, le=200), offset: int = Query(0, ge=0),
               db: Session = Depends(get_db)):
    stmt = select(Media).order_by(Media.id.desc()).limit(limit).offset(offset)
    if q:
        stmt = stmt.where(Media.title.ilike(f"%{q}%"))
    if media_type in ("movie", "tv"):
        stmt = stmt.where(Media.media_type == media_type)
    if enrichment_status in {"pending", "processing", "review", "matched", "failed",
                            "nomatch", "rejected"}:
        stmt = stmt.where(Media.enrichment_status == enrichment_status)
    return db.scalars(stmt).all()

@router.get("/media/{media_id}", response_model=MediaDetailRead)
def media_detail(media_id: int, db: Session = Depends(get_db)):
    row = db.scalar(select(Media).options(
        selectinload(Media.sources).selectinload(SourceItem.source)
    ).where(Media.id == media_id))
    if not row:
        raise HTTPException(404, "Media not found")
    return row

@router.post("/media/{media_id}/enrich")
async def enrich(media_id: int, db: Session = Depends(get_db)):
    row = db.get(Media, media_id)
    if not row:
        raise HTTPException(404, "Media not found")
    try:
        result = await enrich_media(db, row)
        return {"matched": result.matched, "tmdb_id": result.tmdb_id,
                "message": result.message, "status": result.status,
                "candidates": result.candidates}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"TMDB enrichment failed: {exc}") from exc

@router.post("/enrichment/bulk")
async def bulk_enrich(limit: int = Query(20, ge=1, le=20), db: Session = Depends(get_db)):
    if not get_settings().tmdb_api_key:
        raise HTTPException(503, "TMDB_API_KEY is not configured")
    rows = db.scalars(select(Media).where(
        Media.tmdb_id.is_(None),
        Media.enrichment_status.in_(["pending", "failed"])
    ).order_by(Media.id).limit(limit)).all()
    result = await enrich_batch(db, list(rows), concurrency=get_settings().enrichment_concurrency)
    payload = {"processed": result["processed"], "matched": result["matched"],
               "review": result["review"], "failed": result["failed"],
               "duration_seconds": result["duration_seconds"]}
    if result.get("errors"):
        payload["errors"] = result["errors"][:10]
    payload["remaining"] = db.scalar(select(func.count(Media.id)).where(
        Media.tmdb_id.is_(None),
        Media.enrichment_status.in_(["pending", "failed"])
    )) or 0
    return payload

@router.get("/enrichment/review", response_model=list[CandidateRead])
def review_candidates(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    rows = db.execute(select(EnrichmentCandidate, Media.title, Media.year).join(
        Media, Media.id == EnrichmentCandidate.media_id
    ).where(EnrichmentCandidate.status == "pending").order_by(
        EnrichmentCandidate.created_at.desc()
    ).limit(limit)).all()
    return [{
        "id": candidate.id, "media_id": candidate.media_id, "tmdb_id": candidate.tmdb_id,
        "title": candidate.title, "year": candidate.year, "overview": candidate.overview,
        "poster_path": candidate.poster_path, "media_title": media_title, "media_year": media_year
    } for candidate, media_title, media_year in rows]

@router.post("/enrichment/candidates/{candidate_id}/reject")
def reject_candidate(candidate_id: int, db: Session = Depends(get_db)):
    candidate = db.get(EnrichmentCandidate, candidate_id)
    if not candidate or candidate.status != "pending":
        raise HTTPException(404, "Pending candidate not found")
    candidate.status = "rejected"
    media = db.get(Media, candidate.media_id)
    remaining = db.scalar(select(func.count(EnrichmentCandidate.id)).where(
        EnrichmentCandidate.media_id == candidate.media_id,
        EnrichmentCandidate.status == "pending",
        EnrichmentCandidate.id != candidate.id
    )) or 0
    if media and not remaining:
        media.enrichment_status = "rejected"
        media.enrichment_error = "All suggested TMDB candidates were rejected"
    db.commit()
    return {"rejected": True, "remaining_candidates": remaining}

@router.post("/enrichment/candidates/{candidate_id}/accept")
async def confirm_candidate(candidate_id: int, db: Session = Depends(get_db)):
    candidate = db.get(EnrichmentCandidate, candidate_id)
    if not candidate or candidate.status != "pending":
        raise HTTPException(404, "Pending candidate not found")
    try:
        result = await accept_candidate(db, candidate)
        return {"matched": result.matched, "tmdb_id": result.tmdb_id, "message": result.message}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(502, f"TMDB confirmation failed: {exc}") from exc

@router.get("/media/{media_id}/seasons", response_model=list[SeasonRead])
def list_media_seasons(media_id: int, db: Session = Depends(get_db)):
    media = db.get(Media, media_id)
    if not media:
        raise HTTPException(404, "Media not found")
    return db.scalars(select(Season).where(
        Season.media_id == media_id
    ).order_by(Season.season_number)).all()

@router.get("/media/{media_id}/seasons/{season_number}/episodes",
            response_model=list[EpisodeRead])
def list_season_episodes(media_id: int, season_number: int, db: Session = Depends(get_db)):
    season = db.scalar(select(Season).where(
        Season.media_id == media_id,
        Season.season_number == season_number,
    ))
    if not season:
        raise HTTPException(404, "Season not found")
    return db.scalars(select(Episode).where(
        Episode.season_id == season.id
    ).order_by(Episode.episode_number)).all()

@router.post("/media/{media_id}/seasons/{season_number}/refresh")
async def refresh_media_season(media_id: int, season_number: int, db: Session = Depends(get_db)):
    media = db.get(Media, media_id)
    if not media:
        raise HTTPException(404, "Media not found")
    try:
        count = await refresh_season_episodes(db, media, season_number)
        return {"media_id": media_id, "season_number": season_number, "episodes": count}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(502, f"TMDB season refresh failed: {exc}") from exc

@router.get("/artwork/cache")
def artwork_cache_stats():
    settings = get_settings()
    return ArtworkCache(settings.artwork_dir, max_cache_bytes=settings.artwork_max_cache_bytes).cache_stats()

@router.post("/artwork/cache/cleanup")
def cleanup_artwork_cache(
    max_age_days: int | None = Query(None, ge=0, le=3650),
    max_bytes: int | None = Query(None, ge=0),
):
    settings = get_settings()
    cache = ArtworkCache(settings.artwork_dir, max_cache_bytes=settings.artwork_max_cache_bytes)
    try:
        age_limit = settings.artwork_max_age_days if max_age_days is None else max_age_days
        return cache.cleanup(max_age_days=age_limit, max_bytes=max_bytes)
    except OSError as exc:
        raise HTTPException(500, f"Artwork cache cleanup failed: {exc}") from exc

@router.get("/stats")
def stats(db: Session = Depends(get_db)):
    return {
        "media": db.scalar(select(func.count(Media.id))) or 0,
        "sources": db.scalar(select(func.count(Source.id))) or 0,
        "source_items": db.scalar(select(func.count(SourceItem.id))) or 0,
        "enrichment_pending": db.scalar(select(func.count(Media.id)).where(
            Media.enrichment_status == "pending", Media.tmdb_id.is_(None))) or 0,
        "enrichment_review": db.scalar(select(func.count(Media.id)).where(
            Media.enrichment_status == "review")) or 0,
        "enrichment_failed": db.scalar(select(func.count(Media.id)).where(
            Media.enrichment_status == "failed")) or 0,
        "enrichment_matched": db.scalar(select(func.count(Media.id)).where(
            Media.enrichment_status == "matched")) or 0,
        "enrichment_rejected": db.scalar(select(func.count(Media.id)).where(
            Media.enrichment_status == "rejected")) or 0,
    }
