import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session
from mediafusion.artwork import ArtworkCache
from mediafusion.config import get_settings
from mediafusion.models import EnrichmentCandidate, Media, Season
from mediafusion.normalizers import clean_query_title, normalize_title
from mediafusion.providers.tmdb import TMDBCandidate, TMDBClient, TMDBMetadata

@dataclass(frozen=True, slots=True)
class EnrichmentResult:
    matched: bool
    tmdb_id: int | None = None
    message: str = ""
    status: str = "pending"
    candidates: int = 0

def _candidate_keys(candidate: TMDBCandidate) -> set[str]:
    keys = {normalize_title(candidate.title)}
    if candidate.original_title:
        keys.add(normalize_title(candidate.original_title))
    return {key for key in keys if key}

def _match_keys(title: str) -> set[str]:
    keys = {normalize_title(title), normalize_title(clean_query_title(title))}
    return {key for key in keys if key}

def choose_exact_candidate(title: str, year: int | None,
                           candidates: list[TMDBCandidate],
                           year_tolerance: int = 0,
                           unique_fallback: bool = False,
                           min_vote_count: int = 20) -> TMDBCandidate | None:
    """Pick a single trustworthy TMDB candidate.

    Matching is done on both the localized title and ``original_title`` so a
    Chinese TVBox name can match the Chinese release name of a film whose
    English title differs. ``year_tolerance`` provides a conservative second
    pass: it only fires when exactly one candidate falls inside the window, or
    when the leader clearly dominates by vote count. ``unique_fallback`` is the
    last resort for sources whose year field is simply wrong: it only accepts a
    title that exists exactly once on TMDB and has a real vote count.
    """
    keys = _match_keys(title)
    if not keys:
        return None
    same_title = [item for item in candidates if keys & _candidate_keys(item)]
    if not same_title:
        return None
    if year is not None:
        tight = [item for item in same_title if item.year == year]
        if len(tight) == 1:
            return tight[0]
        if len(tight) > 1:
            return None
        if year_tolerance:
            loose = [item for item in same_title
                     if item.year is not None and abs(item.year - year) <= year_tolerance]
            if len(loose) == 1:
                return loose[0]
            if len(loose) > 1:
                ranked = sorted(loose, key=lambda item: item.vote_count or 0, reverse=True)
                top, runner_up = ranked[0], ranked[1]
                if (top.vote_count or 0) >= 50 and (top.vote_count or 0) >= 2 * (runner_up.vote_count or 0):
                    return top
        if unique_fallback and len(same_title) == 1:
            only = same_title[0]
            if (only.vote_count or 0) >= min_vote_count:
                return only
        return None
    if len({item.year for item in same_title}) > 1:
        return None
    return same_title[0] if len(same_title) == 1 else None

# --- shared process-wide runtime -------------------------------------------------
# One TMDBClient/ArtworkCache per process: keeps the TCP+TLS connection pool and the
# response cache alive across every media item instead of rebuilding them per call.
_runtime: tuple[TMDBClient, ArtworkCache] | None = None

def _client_and_cache() -> tuple[TMDBClient, ArtworkCache]:
    global _runtime
    settings = get_settings()
    if not settings.tmdb_api_key:
        raise RuntimeError("TMDB_API_KEY is not configured; add it to .env and restart")
    if _runtime is None:
        _runtime = (
            TMDBClient(
                settings.tmdb_api_key, settings.tmdb_base_url, settings.http_timeout_seconds,
                language=settings.tmdb_language,
                max_connections=settings.tmdb_max_connections,
                max_retries=settings.tmdb_max_retries,
                cache_ttl_seconds=settings.tmdb_cache_ttl_seconds,
            ),
            ArtworkCache(
                settings.artwork_dir, settings.http_timeout_seconds,
                settings.artwork_max_cache_bytes,
                concurrency=settings.artwork_concurrency,
            ),
        )
    return _runtime

async def close_shared_clients() -> None:
    global _runtime
    if _runtime is None:
        return
    client, cache = _runtime
    _runtime = None
    await client.aclose()
    await cache.aclose()

@dataclass(frozen=True, slots=True)
class MediaRef:
    id: int
    title: str
    media_type: str
    year: int | None

@dataclass(slots=True)
class PreparedEnrichment:
    media_id: int
    status: str = "failed"
    tmdb_id: int | None = None
    metadata: TMDBMetadata | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    season_posters: dict[int, str] = field(default_factory=dict)
    message: str = ""
    error: str | None = None
    reviews: list[dict] = field(default_factory=list)
    candidate_count: int = 0

async def _safe_image(cache: ArtworkCache, image_path: str | None, size: str) -> str | None:
    if not image_path:
        return None
    try:
        return await cache.cache_tmdb_image(image_path, size)
    except Exception:  # noqa: BLE001 - a missing image must not fail the whole match
        return None

async def _search_candidates(client: TMDBClient, ref: MediaRef) -> list[TMDBCandidate]:
    variants = [ref.title]
    cleaned = clean_query_title(ref.title)
    if cleaned and normalize_title(cleaned) != normalize_title(ref.title):
        variants.append(cleaned)
    candidates: list[TMDBCandidate] = []
    seen: set[int] = set()
    for index, query in enumerate(variants):
        rows = await client.search(ref.media_type, query)
        for item in rows:
            if item.tmdb_id not in seen:
                seen.add(item.tmdb_id)
                candidates.append(item)
        has_hit = any(_match_keys(ref.title) & _candidate_keys(item) for item in candidates)
        if has_hit or index == len(variants) - 1:
            break
    return candidates

async def prepare_enrichment(client: TMDBClient, cache: ArtworkCache,
                             ref: MediaRef) -> PreparedEnrichment:
    """Network phase: everything here is I/O and contains no database access."""
    started = time.perf_counter()
    try:
        candidates = await _search_candidates(client, ref)
        tolerance = get_settings().enrichment_year_tolerance
        match = choose_exact_candidate(
            ref.title, ref.year, candidates, tolerance,
            unique_fallback=get_settings().enrichment_unique_title_fallback,
        )
        if match:
            details = await client.details(ref.media_type, match.tmdb_id)
            poster, backdrop = await asyncio.gather(
                _safe_image(cache, details.poster_path, "w500"),
                _safe_image(cache, details.backdrop_path, "w1280"),
            )
            season_posters: dict[int, str] = {}
            if details.seasons:
                results = await asyncio.gather(*[
                    _safe_image(cache, summary.poster_path, "w300") for summary in details.seasons
                ])
                season_posters = {
                    summary.season_number: path
                    for summary, path in zip(details.seasons, results) if path
                }
            return PreparedEnrichment(
                media_id=ref.id, status="matched", tmdb_id=match.tmdb_id, metadata=details,
                poster_path=poster, backdrop_path=backdrop, season_posters=season_posters,
                message=f"TMDB metadata matched in {time.perf_counter() - started:.2f}s",
                candidate_count=len(candidates),
            )
        preview_limit = max(0, get_settings().enrichment_preview_limit)
        previews = candidates[:preview_limit]
        review_rows = []
        if previews:
            paths = await asyncio.gather(*[
                _safe_image(cache, item.poster_path, "w185") for item in previews
            ])
            review_rows = [{
                "tmdb_id": item.tmdb_id, "title": item.title, "year": item.year,
                "overview": item.overview, "poster_path": path,
            } for item, path in zip(previews, paths)]
        # 有候选但没命中唯一 → 人工复核；连候选都没有说明这片子 TMDB 库里根本不存在
        # （短剧、自制剧、改名剧大多如此），属于终态 "nomatch"，不能再进待刮削队列，
        # 否则每次批量刮削都会重新拿同一批行去打 TMDB，队头永远不前进。
        status = "review" if candidates else "nomatch"
        return PreparedEnrichment(
            media_id=ref.id, status=status, reviews=review_rows,
            message=("Multiple or non-exact TMDB results require manual review"
                     if candidates else "No TMDB search results"),
            error=None if candidates else "No TMDB search results",
            candidate_count=min(len(candidates), preview_limit),
        )
    except Exception as exc:  # noqa: BLE001 - recorded on the media row
        return PreparedEnrichment(media_id=ref.id, status="failed",
                                  error=f"{type(exc).__name__}: {exc}"[:1000])

def _write_seasons(session: Session, media: Media, details: TMDBMetadata,
                   season_posters: dict[int, str]) -> None:
    existing = {row.season_number: row for row in session.scalars(
        select(Season).where(Season.media_id == media.id)
    )}
    for summary in details.seasons:
        season = existing.get(summary.season_number)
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
        poster = season_posters.get(summary.season_number)
        if poster:
            season.poster_path = poster

def apply_metadata(session: Session, media: Media, details: TMDBMetadata,
                   poster: str | None, backdrop: str | None,
                   season_posters: dict[int, str] | None = None) -> None:
    """Database phase for a matched item. Never performs network I/O."""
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
    if media.media_type == "tv" and details.seasons:
        _write_seasons(session, media, details, season_posters or {})
    media.enrichment_status = "matched"
    media.enrichment_error = None
    media.enriched_at = datetime.now(timezone.utc)
    session.commit()

def apply_prepared(session: Session, media: Media, prepared: PreparedEnrichment,
                   persist: bool = True) -> EnrichmentResult:
    """Write a prepared result for one media row and commit."""
    if prepared.status == "matched" and prepared.metadata is not None:
        apply_metadata(session, media, prepared.metadata, prepared.poster_path,
                       prepared.backdrop_path, prepared.season_posters)
        return EnrichmentResult(True, prepared.tmdb_id, prepared.message, "matched",
                                prepared.candidate_count)
    session.execute(delete(EnrichmentCandidate).where(
        EnrichmentCandidate.media_id == media.id))
    for row in prepared.reviews:
        session.add(EnrichmentCandidate(
            media_id=media.id, tmdb_id=row["tmdb_id"], title=row["title"],
            year=row["year"], overview=row["overview"], poster_path=row["poster_path"],
            status="pending"))
    media.enrichment_status = prepared.status
    media.enrichment_error = prepared.error or (prepared.message
                                                if prepared.status == "review" else None)
    if persist:
        session.commit()
    return EnrichmentResult(False, message=prepared.error or prepared.message,
                            status=prepared.status, candidates=prepared.candidate_count)

def _ref(media: Media) -> MediaRef:
    return MediaRef(media.id, media.title, media.media_type, media.year)

async def enrich_media(session: Session, media: Media) -> EnrichmentResult:
    if media.tmdb_id:
        return EnrichmentResult(True, media.tmdb_id, "This item already has a TMDB match",
                                "matched")
    client, cache = _client_and_cache()
    media_id = media.id
    media.enrichment_status = "processing"
    media.enrichment_error = None
    session.commit()
    prepared = await prepare_enrichment(client, cache, _ref(media))
    media = session.get(Media, media_id)
    if media is None:
        raise LookupError("Media record disappeared during enrichment")
    return apply_prepared(session, media, prepared)

async def enrich_batch(session: Session, media_rows: list[Media],
                       concurrency: int | None = None) -> dict:
    """Scrape a batch: network phase fully concurrent, database phase serialized.

    SQLAlchemy's Session is not safe for concurrent use, so all I/O is fanned out
    first (bounded by ``enrichment_concurrency``) and every write is then applied
    through the single owning session. Wall-clock cost therefore tracks the
    slowest network call rather than the sum of every call, while the database
    stays consistent.
    """
    settings = get_settings()
    if not settings.tmdb_api_key:
        raise RuntimeError("TMDB_API_KEY is not configured; add it to .env and restart")
    client, cache = _client_and_cache()
    started = time.perf_counter()
    refs = [_ref(row) for row in media_rows]
    if not refs:
        return {"processed": 0, "matched": 0, "review": 0, "failed": 0,
                "duration_seconds": 0.0, "errors": []}
    session.execute(update(Media).where(Media.id.in_([ref.id for ref in refs]))
                    .values(enrichment_status="processing", enrichment_error=None))
    session.commit()
    limit = max(1, int(concurrency or settings.enrichment_concurrency))
    semaphore = asyncio.Semaphore(limit)

    async def run(ref: MediaRef) -> PreparedEnrichment:
        async with semaphore:
            return await prepare_enrichment(client, cache, ref)

    prepared_rows = await asyncio.gather(*(run(ref) for ref in refs))
    result = {"processed": 0, "matched": 0, "review": 0, "failed": 0, "errors": []}
    for prepared in prepared_rows:
        media = session.get(Media, prepared.media_id)
        if media is None:
            continue
        try:
            apply_prepared(session, media, prepared)
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            media = session.get(Media, prepared.media_id)
            if media is not None:
                media.enrichment_status = "failed"
                media.enrichment_error = f"{type(exc).__name__}: {exc}"[:1000]
                session.commit()
            prepared.status = "failed"
            prepared.error = f"{type(exc).__name__}: {exc}"[:300]
        result["processed"] += 1
        if prepared.status == "matched":
            result["matched"] += 1
        elif prepared.status == "review":
            result["review"] += 1
        else:
            result["failed"] += 1
            result["errors"].append({"media_id": prepared.media_id,
                                     "error": (prepared.error or "")[:300]})
    session.commit()
    result["duration_seconds"] = round(time.perf_counter() - started, 2)
    return result

async def accept_candidate(session: Session, candidate: EnrichmentCandidate) -> EnrichmentResult:
    client, cache = _client_and_cache()
    media = session.get(Media, candidate.media_id)
    if not media:
        raise LookupError("Media record not found")
    details = await client.details(media.media_type, candidate.tmdb_id)
    poster, backdrop = await asyncio.gather(
        _safe_image(cache, details.poster_path, "w500"),
        _safe_image(cache, details.backdrop_path, "w1280"),
    )
    season_posters: dict[int, str] = {}
    if details.seasons:
        paths = await asyncio.gather(*[
            _safe_image(cache, summary.poster_path, "w300") for summary in details.seasons
        ])
        season_posters = {summary.season_number: path
                          for summary, path in zip(details.seasons, paths) if path}
    apply_metadata(session, media, details, poster, backdrop, season_posters)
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
