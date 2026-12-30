from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_name: str = "MediaFusion"
    database_url: str = "sqlite:///./data/mediafusion.db"
    http_timeout_seconds: float = 20.0
    tmdb_api_key: str = ""
    tmdb_base_url: str = "https://api.themoviedb.org/3"
    # zh-CN makes TMDB return localized titles, so Chinese TVBox names can match exactly
    tmdb_language: str = "zh-CN"
    tmdb_max_retries: int = 3
    tmdb_cache_ttl_seconds: int = 900
    tmdb_max_connections: int = 20
    # how many media items are scraped concurrently (network phase only)
    enrichment_concurrency: int = 8
    # keep-alive connections shared by artwork downloads
    artwork_concurrency: int = 8
    # ±N year tolerance used only when the exact year has no single hit
    enrichment_year_tolerance: int = 1
    # accept a title that exists exactly once on TMDB when the source year is wrong
    enrichment_unique_title_fallback: bool = True
    # review suggestions keep at most this many preview posters
    enrichment_preview_limit: int = 3
    artwork_dir: Path = Path("./data/artwork")
    artwork_max_cache_bytes: int = 2 * 1024 * 1024 * 1024
    artwork_max_age_days: int = 180

@lru_cache
def get_settings() -> Settings:
    return Settings()
