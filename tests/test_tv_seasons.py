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


@pytest.mark.asyncio
async def test_refresh_season_upserts_and_removes_stale_episodes(monkeypatch):
    from types import SimpleNamespace
    from mediafusion import seasons as season_service

    class FakeClient:
        async def season_details(self, tmdb_id, season_number):
            assert (tmdb_id, season_number) == (99, 1)
            return SimpleNamespace(
                tmdb_id=901, season_number=1, name="第一季（更新）",
                overview="更新后的简介", air_date="2020-02-01",
                poster_path=None, vote_average=8.2,
                episodes=[
                    SimpleNamespace(tmdb_id=1001, episode_number=1, name="初见（修订）",
                        overview="修订简介", air_date="2020-02-01", runtime=46,
                        vote_average=8.5, still_path=None),
                    SimpleNamespace(tmdb_id=1002, episode_number=2, name="第二集",
                        overview=None, air_date="2020-02-08", runtime=44,
                        vote_average=8.0, still_path=None),
                ],
            )

    class FakeCache:
        async def cache_tmdb_image(self, path, size):
            return None

    monkeypatch.setattr(season_service, "_client_and_cache", lambda: (FakeClient(), FakeCache()))
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        media = Media(title="示例剧集", normalized_title="示例剧集",
                      media_type="tv", year=2020, tmdb_id=99)
        session.add(media)
        session.flush()
        season = Season(media_id=media.id, season_number=1, name="第一季")
        session.add(season)
        session.flush()
        session.add_all([
            Episode(season_id=season.id, episode_number=1, name="旧名称"),
            Episode(season_id=season.id, episode_number=9, name="已删除分集"),
        ])
        session.commit()

        count = await season_service.refresh_season_episodes(session, media, 1)
        stored = session.scalars(select(Episode).where(
            Episode.season_id == season.id
        ).order_by(Episode.episode_number)).all()
        updated_season = session.get(Season, season.id)
        assert count == 2
        assert [(item.episode_number, item.name) for item in stored] == [
            (1, "初见（修订）"), (2, "第二集")
        ]
        assert updated_season.vote_average == 8.2
    engine.dispose()
