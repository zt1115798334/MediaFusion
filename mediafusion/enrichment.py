import json
from dataclasses import dataclass
from datetime import datetime, timezone
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from mediafusion.artwork import ArtworkCache
from mediafusion.config import get_settings
from mediafusion.models import EnrichmentCandidate, Media, Season
from mediafusion.normalizers import normalize_title
from mediafusion.providers.tmdb import TMDBCandidate, TMDBClient

@dataclass(frozen=True, slots=True)
class EnrichmentResult:
    matched: bool
    tmdb_id: int | None = None
    message: str = ""
    status: str = "pending"
    candidates: int = 0

def choose_exact_candidate(title: str, year: int | None,
                           candidates: list[TMDBCandidate]) -> TMDBCandidate | None:
    key = normalize_title(title)
    exact = [item for item in candidates if normalize_title(item.title) == key]
    if year is not None:
        exact = [item for item in exact if item.year == year]
    elif len({item.year for item in exact}) > 1:
        return None
    return exact[0] if len(exact) == 1 else None

def _client_and_cache():
    settings = get_settings()
    if not settings.tmdb_api_key:
        raise RuntimeError("TMDB_API_KEY is not configured; add it to .env and restart")
    return (
        TMDBClient(settings.tmdb_api_key, settings.tmdb_base_url, settings.http_timeout_seconds),
        ArtworkCache(settings.artwork_dir, settings.http_timeout_seconds),
    )

async def _apply_metadata(session: Session, media: Media, client: TMDBClient,
                          cache: ArtworkCache, tmdb_id: int) -> None:
    details = await client.details(media.media_type, tmdb_id)
    poster = await cache.cache_tmdb_image(details.poster_path, "w500")
    backdrop = await cache.cache_tmdb_image(details.backdrop_path, "w1280")
    media.tmdb_id = details.tmdb_id
    media.original_title = details.original_title
    media.overview = details.overview
    media.tagline = details.tagline
    media.director = details.director
    media.cast = json.dumps(details.cast, ensure_ascii=False)
    media.genres = json.dumps(details.genres, ensure_ascii=False)
    media.production_countries = json.dumps(details.production_countries, ensure_ascii=False)
    media.runtime = details.runtime
    media.vote_average = details.vote_average
    media.vote_count = details.vote_count
    if details.year and not media.year:
        media.year = details.year
    if poster:
        media.poster_path = poster
    if backdrop:
        media.backdrop_path = backdrop
    if media.media_type == "tv":
        for summary in details.seasons:
            season = session.scalar(select(Season).where(
                Season.media_id == media.id,
                Season.season_number == summary.season_number,
            ))
            if season is None:
                season = Season(media_id=media.id, season_number=summary.season_number,
                                name=summary.name)
                session.add(season)
            season.tmdb_id = summary.tmdb_id or None
            season.name = summary.name
            season.overview = summary.overview
            season.air_date = summary.air_date
            season.episode_count = summary.episode_count
            season.vote_average = summary.vote_average
            season_poster = await cache.cache_tmdb_image(summary.poster_path, "w300")
            if season_poster:
                season.poster_path = season_poster
    media.enrichment_status = "matched"
    media.enrichment_error = None
    media.enriched_at = datetime.now(timezone.utc)
    session.commit()

async def enrich_media(session: Session, media: Media) -> EnrichmentResult:
    if media.tmdb_id:
        return EnrichmentResult(True, media.tmdb_id, "This item already has a TMDB match",
                                "matched")
    client, cache = _client_and_cache()
    media.enrichment_status = "processing"
    media.enrichment_error = None
    session.commit()
    try:
        candidates = await client.search(media.media_type, media.title)
        match = choose_exact_candidate(media.title, media.year, candidates)
        if match:
            await _apply_metadata(session, media, client, cache, match.tmdb_id)
            return EnrichmentResult(True, match.tmdb_id,
                                    "TMDB metadata matched and artwork cached", "matched")
        session.execute(delete(EnrichmentCandidate).where(
            EnrichmentCandidate.media_id == media.id))
        for item in candidates[:10]:
            preview = await cache.cache_tmdb_image(item.poster_path, "w185")
            session.add(EnrichmentCandidate(
                media_id=media.id, tmdb_id=item.tmdb_id, title=item.title,
                year=item.year, overview=item.overview, poster_path=preview,
                status="pending"))
        media.enrichment_status = "review" if candidates else "failed"
        media.enrichment_error = (
            "Multiple or non-exact TMDB results require manual review"
            if candidates else "No TMDB search results"
        )
        session.commit()
        return EnrichmentResult(False, message=media.enrichment_error,
                                status=media.enrichment_status, candidates=min(len(candidates), 10))
    except Exception as exc:
        session.rollback()
        media = session.get(Media, media.id)
        if media:
            media.enrichment_status = "failed"
            media.enrichment_error = str(exc)[:1000]
            session.commit()
        raise

async def accept_candidate(session: Session, candidate: EnrichmentCandidate) -> EnrichmentResult:
    client, cache = _client_and_cache()
    media = session.get(Media, candidate.media_id)
    if not media:
        raise LookupError("Media record not found")
    await _apply_metadata(session, media, client, cache, candidate.tmdb_id)
    for other in session.scalars(select(EnrichmentCandidate).where(
        EnrichmentCandidate.media_id == media.id,
        EnrichmentCandidate.id != candidate.id,
        EnrichmentCandidate.status == "pending"
    )):
        other.status = "rejected"
    candidate.status = "accepted"
    session.commit()
    return EnrichmentResult(True, candidate.tmdb_id, "Candidate accepted and metadata updated",
                            "matched")
