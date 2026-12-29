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

class TMDBClient:
    def __init__(self, api_key: str, base_url: str = "https://api.themoviedb.org/3",
                 timeout: float = 15.0, transport: httpx.AsyncBaseTransport | None = None):
        if not api_key:
            raise ValueError("TMDB_API_KEY is not configured")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport

    async def search(self, media_type: str, query: str) -> list[TMDBCandidate]:
        if media_type not in {"movie", "tv"}:
            raise ValueError("TMDB media type must be movie or tv")
        endpoint = "search/movie" if media_type == "movie" else "search/tv"
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            response = await client.get(f"{self.base_url}/{endpoint}",
                params={"api_key": self.api_key, "query": query, "include_adult": "false"})
            response.raise_for_status()
            payload = response.json()
        results = payload.get("results", []) if isinstance(payload, dict) else []
        candidates = []
        for row in results:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            title = row.get("title") if media_type == "movie" else row.get("name")
            if not title:
                continue
            date_value = row.get("release_date") if media_type == "movie" else row.get("first_air_date")
            try:
                year = date.fromisoformat(date_value).year if date_value else None
            except (TypeError, ValueError):
                year = None
            candidates.append(TMDBCandidate(
                tmdb_id=int(row["id"]), title=str(title), media_type=media_type, year=year,
                overview=row.get("overview") or None, poster_path=row.get("poster_path"),
                backdrop_path=row.get("backdrop_path")))
        return candidates
