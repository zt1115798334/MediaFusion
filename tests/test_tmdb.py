import httpx
import pytest
from mediafusion.enrichment import choose_exact_candidate
from mediafusion.providers.tmdb import TMDBCandidate, TMDBClient

def candidate(tmdb_id, title, year):
    return TMDBCandidate(tmdb_id, title, "movie", year, "overview",
                         "/poster.jpg", "/backdrop.jpg", 7.5)

def test_tmdb_requires_exact_title_and_year():
    rows = [candidate(1, "示例电影", 2022), candidate(2, "示例电影", 2024)]
    assert choose_exact_candidate("示例电影", 2024, rows).tmdb_id == 2
    assert choose_exact_candidate("示例电影", 2023, rows) is None

def test_tmdb_without_year_rejects_ambiguous_years():
    rows = [candidate(1, "示例电影", 2022), candidate(2, "示例电影", 2024)]
    assert choose_exact_candidate("示例电影", None, rows) is None

def test_tmdb_normalizes_compatibility_characters():
    rows = [candidate(7, "ＡＢＣ：电影", 2021)]
    assert choose_exact_candidate("ABC 电影", 2021, rows).tmdb_id == 7

@pytest.mark.asyncio
async def test_tmdb_details_parses_credits_and_metadata():
    async def handler(request):
        assert request.url.path.endswith("/movie/42")
        return httpx.Response(200, json={
            "id": 42, "title": "示例电影", "original_title": "Example",
            "release_date": "2024-03-01", "overview": "简介", "tagline": "标语",
            "poster_path": "/p.jpg", "backdrop_path": "/b.jpg",
            "genres": [{"name": "剧情"}], "production_countries": [{"name": "美国"}],
            "runtime": 123, "vote_average": 8.2, "vote_count": 99,
            "credits": {"crew": [{"job": "Director", "name": "导演甲"}],
                        "cast": [{"name": "演员甲"}, {"name": "演员乙"}]}
        })
    client = TMDBClient("test-key", transport=httpx.MockTransport(handler))
    result = await client.details("movie", 42)
    assert result.year == 2024
    assert result.director == "导演甲"
    assert result.cast == ["演员甲", "演员乙"]
    assert result.genres == ["剧情"]
    assert result.runtime == 123
    assert result.vote_average == 8.2
