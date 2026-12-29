import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from mediafusion.database import Base
from mediafusion.models import Episode, Media, Season
from mediafusion.providers.tmdb import TMDBClient


@pytest.mark.asyncio
async def test_tv_details_returns_season_index():
    async def handler(request):
        assert request.url.path.endswith("/tv/99")
        return httpx.Response(200, json={
            "id": 99, "name": "示例剧集", "original_name": "Example Series",
            "first_air_date": "2020-01-01", "seasons": [
                {"id": 901, "season_number": 1, "name": "第一季",
                 "overview": "简介", "poster_path": "/s1.jpg",
                 "air_date": "2020-02-01", "episode_count": 8, "vote_average": 7.8},
                {"id": 902, "season_number": 2, "name": "第二季", "episode_count": 10},
            ],
            "credits": {"crew": [], "cast": []},
        })

    client = TMDBClient("test-key", transport=httpx.MockTransport(handler))
    result = await client.details("tv", 99)
    assert [(s.season_number, s.episode_count) for s in result.seasons] == [(1, 8), (2, 10)]
    assert result.seasons[0].poster_path == "/s1.jpg"


@pytest.mark.asyncio
async def test_tmdb_season_details_parses_episodes():
    async def handler(request):
        assert request.url.path.endswith("/tv/99/season/1")
        return httpx.Response(200, json={
            "id": 901, "season_number": 1, "name": "第一季",
            "overview": "季简介", "poster_path": "/season.jpg",
            "air_date": "2020-02-01",
            "episodes": [{
                "id": 1001, "episode_number": 1, "name": "初见",
                "overview": "第一集简介", "air_date": "2020-02-01",
                "runtime": 45, "still_path": "/still.jpg", "vote_average": 8.1,
            }],
        })

    client = TMDBClient("test-key", transport=httpx.MockTransport(handler))
    result = await client.season_details(99, 1)
    assert result.season_number == 1
    assert result.episodes[0].name == "初见"
    assert result.episodes[0].runtime == 45


def test_seasons_and_episodes_persist():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        media = Media(title="示例剧集", normalized_title="示例剧集",
                      media_type="tv", year=2020, tmdb_id=99)
        session.add(media)
        session.flush()
        season = Season(media_id=media.id, season_number=1, name="第一季", episode_count=1)
        session.add(season)
        session.flush()
        session.add(Episode(season_id=season.id, episode_number=1, name="初见", runtime=45))
        session.commit()
        stored_season = session.scalar(select(Season).where(Season.media_id == media.id))
        stored_episode = session.scalar(select(Episode).where(Episode.season_id == season.id))
        assert stored_season.name == "第一季"
        assert stored_episode.runtime == 45
    engine.dispose()
