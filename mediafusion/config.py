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
    artwork_dir: Path = Path("./data/artwork")
    artwork_max_cache_bytes: int = 2 * 1024 * 1024 * 1024
    artwork_max_age_days: int = 180

@lru_cache
def get_settings() -> Settings:
    return Settings()
