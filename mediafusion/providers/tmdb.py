from dataclasses import dataclass
from datetime import date
import httpx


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
    def __init__(self, api_key: str, base_url: str = "https://api.themoviedb.org/3",
                 timeout: float = 15.0, transport: httpx.AsyncBaseTransport | None = None):
        if not api_key:
            raise ValueError("TMDB_API_KEY is not configured")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport

    async def _get(self, path: str, params: dict | None = None) -> dict:
        query = {"api_key": self.api_key, **(params or {})}
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            response = await client.get(f"{self.base_url}/{path.lstrip('/')}", params=query)
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("TMDB returned an invalid response")
        return payload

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
                vote_average=row.get("vote_average")))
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
