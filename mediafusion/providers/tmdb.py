from dataclasses import dataclass
from datetime import date
import asyncio
import time
import httpx

DEFAULT_LANGUAGE = "zh-CN"


@dataclass(frozen=True, slots=True)
class TMDBCandidate:
    tmdb_id: int
    title: str
    media_type: str
    year: int | None
    overview: str | None
    poster_path: str | None
    backdrop_path: str | None
    vote_average: float | None = None
    original_title: str | None = None
    vote_count: int | None = None


@dataclass(frozen=True, slots=True)
class TMDBSeasonSummary:
    tmdb_id: int
    season_number: int
    name: str
    overview: str | None
    poster_path: str | None
    air_date: str | None
    episode_count: int
    vote_average: float | None


@dataclass(frozen=True, slots=True)
class TMDBEpisode:
    tmdb_id: int
    episode_number: int
    name: str
    overview: str | None
    air_date: str | None
    runtime: int | None
    still_path: str | None
    vote_average: float | None


@dataclass(frozen=True, slots=True)
class TMDBSeasonDetails:
    tmdb_id: int
    season_number: int
    name: str
    overview: str | None
    poster_path: str | None
    air_date: str | None
    episodes: list[TMDBEpisode]


@dataclass(frozen=True, slots=True)
class TMDBMetadata:
    tmdb_id: int
    title: str
    original_title: str | None
    media_type: str
    year: int | None
    overview: str | None
    tagline: str | None
    poster_path: str | None
    backdrop_path: str | None
    genres: list[str]
    production_countries: list[str]
    runtime: int | None
    vote_average: float | None
    vote_count: int | None
    director: str | None
    cast: list[str]
    seasons: list[TMDBSeasonSummary]


class TMDBClient:
    """TMDB API client with connection reuse, in-flight de-duplication and a short TTL cache.

    The previous implementation opened a brand new ``httpx.AsyncClient`` for every
    request, which forced a full TCP + TLS handshake (~700 ms on a cross-border link)
    for each call. One client is now kept alive per process and shared by every
    request, and identical concurrent requests share a single network round trip.
    """

    def __init__(self, api_key: str, base_url: str = "https://api.themoviedb.org/3",
                 timeout: float = 15.0, transport: httpx.AsyncBaseTransport | None = None,
                 language: str | None = DEFAULT_LANGUAGE,
                 max_connections: int = 20, max_retries: int = 3,
                 cache_ttl_seconds: int = 900):
        if not api_key:
            raise ValueError("TMDB_API_KEY is not configured")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport
        self.language = (language or "").strip() or None
        self.max_connections = max(1, int(max_connections))
        self.max_retries = max(1, int(max_retries))
        self.cache_ttl_seconds = max(0, int(cache_ttl_seconds))
        self._http: httpx.AsyncClient | None = None
        self._cache: dict[tuple, tuple[float, dict]] = {}
        self._inflight: dict[tuple, asyncio.Task] = {}

    # -- transport ---------------------------------------------------------
    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=min(10.0, self.timeout)),
                limits=httpx.Limits(max_connections=self.max_connections,
                                    max_keepalive_connections=self.max_connections),
                transport=self.transport,
                follow_redirects=False,
            )
        return self._http

    async def aclose(self) -> None:
        self._cache.clear()
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def _fetch(self, url: str, query: dict) -> dict:
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = await self._client().get(url, params=query)
                if response.status_code == 429 or response.status_code >= 500:
                    retry_after = response.headers.get("retry-after")
                    delay = float(retry_after) if retry_after and retry_after.isdigit() else 0.4 * (2 ** attempt)
                    if attempt == self.max_retries - 1:
                        response.raise_for_status()
                    await asyncio.sleep(min(delay, 8.0))
                    continue
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("TMDB returned an invalid response")
                return payload
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = exc
                if attempt == self.max_retries - 1:
                    raise
                await asyncio.sleep(min(0.4 * (2 ** attempt), 8.0))
        raise last_error or RuntimeError("TMDB request failed")

    async def _get(self, path: str, params: dict | None = None) -> dict:
        query = {"api_key": self.api_key, **(params or {})}
        if self.language:
            query.setdefault("language", self.language)
        key = (path.lstrip("/"), tuple(sorted(query.items())))
        if self.cache_ttl_seconds:
            hit = self._cache.get(key)
            if hit and hit[0] > time.monotonic():
                return hit[1]
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.ensure_future(self._fetch(
                f"{self.base_url}/{path.lstrip('/')}", query))
            self._inflight[key] = task
            task.add_done_callback(lambda _t, _k=key: self._inflight.pop(_k, None))
        payload = await asyncio.shield(task)
        if not isinstance(payload, dict):
            raise ValueError("TMDB returned an invalid response")
        if self.cache_ttl_seconds:
            if len(self._cache) > 4096:
                self._cache.clear()
            self._cache[key] = (time.monotonic() + self.cache_ttl_seconds, payload)
        return payload

    # -- parsing -----------------------------------------------------------
    @staticmethod
    def _year(value: str | None) -> int | None:
        try:
            return date.fromisoformat(value).year if value else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _season_summary(row: dict) -> TMDBSeasonSummary | None:
        if not isinstance(row, dict) or row.get("season_number") is None:
            return None
        return TMDBSeasonSummary(
            tmdb_id=int(row.get("id") or 0),
            season_number=int(row["season_number"]),
            name=str(row.get("name") or f"Season {row['season_number']}"),
            overview=row.get("overview") or None,
            poster_path=row.get("poster_path"),
            air_date=row.get("air_date") or None,
            episode_count=int(row.get("episode_count") or 0),
            vote_average=float(row["vote_average"]) if row.get("vote_average") is not None else None,
        )

    async def search(self, media_type: str, query: str) -> list[TMDBCandidate]:
        if media_type not in {"movie", "tv"}:
            raise ValueError("TMDB media type must be movie or tv")
        endpoint = "search/movie" if media_type == "movie" else "search/tv"
        payload = await self._get(endpoint, {"query": query, "include_adult": "false"})
        candidates = []
        for row in payload.get("results", []):
            if not isinstance(row, dict) or not row.get("id"):
                continue
            title = row.get("title") if media_type == "movie" else row.get("name")
            if not title:
                continue
            date_value = row.get("release_date") if media_type == "movie" else row.get("first_air_date")
            candidates.append(TMDBCandidate(
                tmdb_id=int(row["id"]), title=str(title), media_type=media_type,
                year=self._year(date_value), overview=row.get("overview") or None,
                poster_path=row.get("poster_path"), backdrop_path=row.get("backdrop_path"),
                vote_average=row.get("vote_average"),
                original_title=(row.get("original_title") if media_type == "movie"
                                else row.get("original_name")) or None,
                vote_count=int(row["vote_count"]) if row.get("vote_count") is not None else None))
        return candidates

    async def details(self, media_type: str, tmdb_id: int) -> TMDBMetadata:
        if media_type not in {"movie", "tv"}:
            raise ValueError("TMDB media type must be movie or tv")
        payload = await self._get(f"{media_type}/{tmdb_id}", {"append_to_response": "credits"})
        is_movie = media_type == "movie"
        title = payload.get("title") if is_movie else payload.get("name")
        if not title:
            raise ValueError("TMDB detail response has no title")
        date_value = payload.get("release_date") if is_movie else payload.get("first_air_date")
        credits = payload.get("credits") or {}
        crew = credits.get("crew") or []
        directors = [p.get("name") for p in crew if p.get("job") == "Director" and p.get("name")]
        cast = [p.get("name") for p in (credits.get("cast") or [])[:12] if p.get("name")]
        genres = [g.get("name") for g in payload.get("genres", []) if g.get("name")]
        countries = [c.get("name") for c in payload.get("production_countries", []) if c.get("name")]
        runtime = payload.get("runtime") if is_movie else (
            (payload.get("episode_run_time") or [None])[0]
        )
        seasons = []
        if not is_movie:
            seasons = [
                summary for row in payload.get("seasons", [])
                if (summary := self._season_summary(row)) is not None
            ]
        return TMDBMetadata(
            tmdb_id=int(payload["id"]), title=str(title),
            original_title=payload.get("original_title") if is_movie else payload.get("original_name"),
            media_type=media_type, year=self._year(date_value),
            overview=payload.get("overview") or None, tagline=payload.get("tagline") or None,
            poster_path=payload.get("poster_path"), backdrop_path=payload.get("backdrop_path"),
            genres=genres, production_countries=countries,
            runtime=int(runtime) if runtime else None,
            vote_average=float(payload["vote_average"]) if payload.get("vote_average") is not None else None,
            vote_count=int(payload["vote_count"]) if payload.get("vote_count") is not None else None,
            director=", ".join(dict.fromkeys(directors)) or None, cast=cast, seasons=seasons)

    async def season_details(self, tmdb_id: int, season_number: int) -> TMDBSeasonDetails:
        if season_number < 0:
            raise ValueError("Season number must be zero or greater")
        payload = await self._get(f"tv/{tmdb_id}/season/{season_number}")
        if payload.get("season_number") is None:
            raise ValueError("TMDB season response has no season number")
        episodes = []
        for row in payload.get("episodes", []):
            if not isinstance(row, dict) or row.get("episode_number") is None:
                continue
            runtime = row.get("runtime")
            episodes.append(TMDBEpisode(
                tmdb_id=int(row.get("id") or 0),
                episode_number=int(row["episode_number"]),
                name=str(row.get("name") or f"Episode {row['episode_number']}"),
                overview=row.get("overview") or None,
                air_date=row.get("air_date") or None,
                runtime=int(runtime) if runtime else None,
                still_path=row.get("still_path"),
                vote_average=float(row["vote_average"]) if row.get("vote_average") is not None else None,
            ))
        return TMDBSeasonDetails(
            tmdb_id=int(payload.get("id") or 0),
            season_number=int(payload["season_number"]),
            name=str(payload.get("name") or f"Season {payload['season_number']}"),
            overview=payload.get("overview") or None,
            poster_path=payload.get("poster_path"),
            air_date=payload.get("air_date") or None,
            episodes=episodes,
        )
