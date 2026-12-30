import asyncio
import httpx
import pytest
from mediafusion.enrichment import choose_exact_candidate
from mediafusion.normalizers import clean_query_title
from mediafusion.providers.tmdb import TMDBCandidate, TMDBClient


def candidate(tmdb_id, title, year, original_title=None, vote_count=500):
    return TMDBCandidate(tmdb_id, title, "movie", year, "overview", "/p.jpg", "/b.jpg",
                         7.5, original_title, vote_count)


def test_clean_query_title_strips_release_noise():
    assert clean_query_title("【高清修复版】流浪地球 1080P") == "流浪地球"
    assert clean_query_title("让子弹飞 国语中字 BD") == "让子弹飞"
    assert clean_query_title("老友记 第一季") == "老友记"
    # a digit inside the real title must survive
    assert clean_query_title("战狼2") == "战狼2"


def test_candidate_matches_localized_or_original_title():
    rows = [candidate(1, "The Wandering Earth", 2019, original_title="流浪地球")]
    assert choose_exact_candidate("流浪地球", 2019, rows).tmdb_id == 1
    rows = [candidate(2, "流浪地球", 2019, original_title="The Wandering Earth")]
    assert choose_exact_candidate("流浪地球", 2019, rows).tmdb_id == 2


def test_year_tolerance_only_when_single_candidate():
    rows = [candidate(1, "示例电影", 2019)]
    assert choose_exact_candidate("示例电影", 2020, rows) is None
    assert choose_exact_candidate("示例电影", 2020, rows, year_tolerance=1).tmdb_id == 1


def test_year_tolerance_rejects_ambiguous_window():
    rows = [candidate(1, "示例电影", 2019), candidate(2, "示例电影", 2021)]
    assert choose_exact_candidate("示例电影", 2020, rows, year_tolerance=1) is None


def test_unique_title_fallback_respects_vote_count():
    rows = [candidate(1, "示例电影", 2019, vote_count=500)]
    assert choose_exact_candidate("示例电影", 2010, rows) is None
    assert choose_exact_candidate("示例电影", 2010, rows, unique_fallback=True).tmdb_id == 1
    weak = [candidate(2, "冷门影片", 2019, vote_count=1)]
    assert choose_exact_candidate("冷门影片", 2010, weak, unique_fallback=True) is None


@pytest.mark.asyncio
async def test_client_reuses_one_connection_and_dedupes_requests():
    calls = []

    async def handler(request):
        calls.append(request.url)
        await asyncio.sleep(0.05)
        return httpx.Response(200, json={"results": [{
            "id": 1, "title": "示例电影", "release_date": "2019-01-01",
            "overview": "简介", "poster_path": "/p.jpg", "backdrop_path": "/b.jpg",
            "vote_average": 8.0, "vote_count": 100}]})

    client = TMDBClient("test-key", transport=httpx.MockTransport(handler),
                        cache_ttl_seconds=60)
    results = await asyncio.gather(*[client.search("movie", "示例电影") for _ in range(5)])
    assert all(rows for rows in results)
    assert len(calls) == 1, "identical concurrent searches must share one request"
    await client.search("movie", "示例电影")
    assert len(calls) == 1, "second call must be served from the response cache"
    await client.aclose()
