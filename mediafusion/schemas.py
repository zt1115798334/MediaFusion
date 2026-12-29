from pydantic import BaseModel, ConfigDict, Field, HttpUrl

class SourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    base_url: HttpUrl
    enabled: bool = True

class TVBoxConfigRequest(BaseModel):
    config_url: HttpUrl
    site_keys: list[str] | None = None


class TVBoxSpiderInspectRequest(BaseModel):
    config_url: HttpUrl
    site_key: str = Field(min_length=1, max_length=300)


class SourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    base_url: str
    enabled: bool

class MediaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    media_type: str
    year: int | None
    tmdb_id: int | None
    overview: str | None
    poster_path: str | None
    backdrop_path: str | None
    director: str | None = None
    cast: str | None = None
    genres: str | None = None
    production_countries: str | None = None
    runtime: int | None = None
    vote_average: float | None = None
    enrichment_status: str = "pending"
    enrichment_error: str | None = None

class MediaSourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source_id: int
    source_title: str
    play_url: str | None
    detail_url: str | None
    source: SourceRead

class MediaDetailRead(MediaRead):
    original_title: str | None = None
    tagline: str | None = None
    vote_count: int | None = None
    sources: list[MediaSourceRead]

class CandidateRead(BaseModel):
    id: int
    media_id: int
    tmdb_id: int
    title: str
    year: int | None
    overview: str | None
    poster_path: str | None
    media_title: str
    media_year: int | None

class SeasonRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    media_id: int
    tmdb_id: int | None
    season_number: int
    name: str
    overview: str | None
    poster_path: str | None
    air_date: str | None
    episode_count: int
    vote_average: float | None

class EpisodeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    season_id: int
    tmdb_id: int | None
    episode_number: int
    name: str
    overview: str | None
    air_date: str | None
    runtime: int | None
    still_path: str | None
    vote_average: float | None

class ScheduleUpdate(BaseModel):
    enabled: bool | None = None
    interval_minutes: int | None = Field(default=None, ge=15, le=10080)
    pages_per_source: int | None = Field(default=None, ge=1, le=100)
    enrichment_batch_size: int | None = Field(default=None, ge=1, le=20)
