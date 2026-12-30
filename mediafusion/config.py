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
    # poster cache proxy: TV clients ask /api/v1/img?u=... instead of hammering
    # the CMS source site (slow, hotlink-protected, 1-2 MB originals)
    img_cache_dir: Path = Path("./data/imgcache")
    img_cache_max_bytes: int = 2 * 1024 * 1024 * 1024
    img_cache_max_age_days: int = 60
    img_client_cache_seconds: int = 7 * 24 * 3600
    img_default_width: int = 480
    img_default_quality: int = 78
    img_fetch_timeout_seconds: float = 15.0
    img_fetch_concurrency: int = 6
    # LAN CMS sources point at private addresses, so they stay allowed by default
    img_allow_private_hosts: bool = True

@lru_cache
def get_settings() -> Settings:
    return Settings()
