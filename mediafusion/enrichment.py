from dataclasses import dataclass
from sqlalchemy.orm import Session
from mediafusion.artwork import ArtworkCache
from mediafusion.config import get_settings
from mediafusion.models import Media
from mediafusion.normalizers import normalize_title
from mediafusion.providers.tmdb import TMDBCandidate, TMDBClient

@dataclass(frozen=True, slots=True)
class EnrichmentResult:
    matched: bool
    tmdb_id: int | None = None
    message: str = ""

def choose_exact_candidate(title: str, year: int | None,
                           candidates: list[TMDBCandidate]) -> TMDBCandidate | None:
    key = normalize_title(title)
    exact = [item for item in candidates if normalize_title(item.title) == key]
    if year is not None:
        exact = [item for item in exact if item.year == year]
    elif len({item.year for item in exact}) > 1:
        return None
    return exact[0] if len(exact) == 1 else None

async def enrich_media(session: Session, media: Media) -> EnrichmentResult:
    settings = get_settings()
    if not settings.tmdb_api_key:
        raise RuntimeError("TMDB_API_KEY is not configured; add it to .env and restart")
    if media.tmdb_id:
        return EnrichmentResult(True, media.tmdb_id, "This item already has a TMDB match")
    client = TMDBClient(settings.tmdb_api_key, settings.tmdb_base_url,
                        settings.http_timeout_seconds)
    candidates = await client.search(media.media_type, media.title)
    match = choose_exact_candidate(media.title, media.year, candidates)
    if match is None:
        return EnrichmentResult(False, message="No unique exact title/year match; metadata was not changed")
    cache = ArtworkCache(settings.artwork_dir, settings.http_timeout_seconds)
    poster = await cache.cache_tmdb_image(match.poster_path, "w500")
    backdrop = await cache.cache_tmdb_image(match.backdrop_path, "w1280")
    media.tmdb_id = match.tmdb_id
    media.overview = match.overview
    if poster:
        media.poster_path = poster
    if backdrop:
        media.backdrop_path = backdrop
    session.commit()
    return EnrichmentResult(True, match.tmdb_id, "TMDB metadata matched and artwork cached")
