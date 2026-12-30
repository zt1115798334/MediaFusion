import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from mediafusion.database import Base
from mediafusion.models import Media, Source, SourceItem
from mediafusion.tvbox_api import _get_db, router


def build_client() -> TestClient:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)

    session.add_all([
        Media(title="流浪地球", normalized_title="流浪地球",
              original_title="The Wandering Earth", media_type="movie",
              year=2019, poster_path="/artwork/a.jpg", backdrop_path="/artwork/b.jpg",
              overview="太阳即将毁灭", tagline="带着地球去流浪",
              director="郭帆", cast=json.dumps(["吴京", "屈楚萧"]),
              genres=json.dumps(["科幻", "灾难"]),
              production_countries=json.dumps(["中国"]),
              runtime=125, vote_average=6.8, enrichment_status="matched"),
        Media(title="老友记", normalized_title="老友记",
              original_title="Friends", media_type="tv", year=1994,
              poster_path="/artwork/c.jpg", vote_average=8.4,
              enrichment_status="matched"),
        Media(title="未刮削的片子", normalized_title="未刮削的片子",
              media_type="movie", year=2020, enrichment_status="pending"),
    ])
    session.add_all([
        Source(name="量子资源", base_url="https://q.com/api.php/provide/vod/"),
        Source(name="非凡资源", base_url="https://f.com/api.php/provide/vod"),
    ])
    session.commit()
    session.add_all([
        SourceItem(source_id=1, media_id=1, external_id="8801", source_title="流浪地球",
                   play_url="正片$https://q.com/play/8801.m3u8"),
        SourceItem(source_id=2, media_id=1, external_id="9902", source_title="流浪地球",
                   play_url=None),
    ])
    session.commit()

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")

    def override():
        yield session

    app.dependency_overrides[_get_db] = override
    return TestClient(app)


def test_home_call_returns_class_and_scraped_shelf():
    """TVBoxOSC calls the bare api URL and parses {"class":[...], "list":[...]}."""
    client = build_client()
    payload = client.get("/api/v1/tvbox/vod").json()
    assert [row["type_id"] for row in payload["class"]] == ["1", "2", "3"]
    assert payload["total"] == 2, "home shelf only lists scraped rows"
    assert [row["vod_name"] for row in payload["list"]] == ["老友记", "流浪地球"]
    assert payload["list"][1]["vod_play_from"] == "量子资源$$$非凡资源"
    assert payload["limit"] == "20", "client parses limit with Integer.parseInt"


def test_category_page_uses_ac_detail_with_t_and_pg():
    """Category grids ask for ac=detail&t=..&pg=.. — no ids at all."""
    client = build_client()
    payload = client.get("/api/v1/tvbox/vod",
                         params={"ac": "detail", "t": "1", "pg": "1"}).json()
    assert {row["vod_id"] for row in payload["list"]} == {1, 3}
    assert payload["total"] == 2 and payload["pagecount"] == 1
    item = next(row for row in payload["list"] if row["vod_id"] == 1)
    assert item["vod_pic"] == "http://testserver/artwork/a.jpg"
    assert item["type_name"] == "科幻、灾难"
    assert item["vod_year"] == "2019"
    assert item["vod_remarks"] == "TMDB 6.8"
    assert "vod_play_from" not in item, "grid rows stay light, play lines come from detail"

    series = client.get("/api/v1/tvbox/vod", params={"ac": "detail", "t": "2"}).json()
    assert [row["vod_id"] for row in series["list"]] == [2]


def test_search_uses_wd_with_ac_detail():
    client = build_client()
    by_chinese = client.get("/api/v1/tvbox/vod",
                            params={"wd": "流浪", "ac": "detail"}).json()
    assert [row["vod_name"] for row in by_chinese["list"]] == ["流浪地球"]
    by_english = client.get("/api/v1/tvbox/vod",
                            params={"wd": "Friends", "ac": "detail"}).json()
    assert [row["vod_name"] for row in by_english["list"]] == ["老友记"]


def test_detail_builds_play_lines_with_fallback():
    client = build_client()
    payload = client.get("/api/v1/tvbox/vod",
                         params={"ac": "detail", "ids": "1"}).json()
    assert payload["total"] == 1
    row = payload["list"][0]
    assert row["vod_actor"] == "吴京、屈楚萧"
    assert row["vod_director"] == "郭帆"
    assert row["vod_content"] == "太阳即将毁灭"
    assert row["vod_play_from"] == "量子资源$$$非凡资源"
    lines = row["vod_play_url"].split("$" * 3)
    assert len(lines) == 2, "one play line per source, order must match vod_play_from"
    assert lines[0] == "正片$https://q.com/play/8801.m3u8"
    assert lines[1] == "正片$https://f.com/api.php/provide/vod?ac=detail&ids=9902"


def test_detail_keeps_requested_order_and_skips_unknown_ids():
    client = build_client()
    payload = client.get("/api/v1/tvbox/vod",
                         params={"ac": "detail", "ids": "3,1,999"}).json()
    assert [row["vod_id"] for row in payload["list"]] == [3, 1]


def test_my_tab_is_left_to_the_client_local_db():
    client = build_client()
    payload = client.get("/api/v1/tvbox/vod", params={"t": "my0"}).json()
    assert payload["list"] == [] and payload["total"] == 0


def test_config_and_classes_endpoints():
    client = build_client()
    assert [row["type_id"] for row in client.get("/api/v1/tvbox/classes").json()["class"]] \
        == ["1", "2", "3"]
    config = client.get("/api/v1/tvbox/config").json()
    site = config["sites"][0]
    assert site["api"] == "http://testserver/api/v1/tvbox/vod"
    assert site["type"] == 1 and site["searchable"] == 1
    assert site["categories"] == ["电影", "剧集", "全部"]
    assert len(config["sites"]) == 1, "higher types mean jar/JS runtimes for both forks"
    # both config dialects must be present so either fork accepts the file
    for key in ("lives", "wall", "pars", "parses", "flags", "rules"):
        assert config[key] == []
    # poster cache proxy is advertised so clients can wrap CMS posters themselves
    assert config["imgProxy"] == "http://testserver/api/v1/img?w=480&u="
    assert config["imgProxyWidth"] == 480 and config["imgProxyBackdropWidth"] == 780


def test_wall_endpoint_serves_full_shelves_in_one_round_trip():
    """The TV wall fetches once: every shelf carries backdrop and play lines."""
    client = build_client()

    wall = client.get("/api/v1/tvbox/wall?limit=3").json()
    assert [row["key"] for row in wall["rows"]] == ["latest", "movie", "tv", "top"]

    movie = next(row for row in wall["rows"] if row["key"] == "movie")
    item = movie["items"][0]
    assert item["vod_name"] == "流浪地球"
    assert item["vod_backdrop"] == "http://testserver/artwork/b.jpg"
    assert item["vod_play_from"] == "量子资源$$$非凡资源"
    assert item["vod_content"] == "太阳即将毁灭"

    top = client.get("/api/v1/tvbox/wall?rows=top&limit=1").json()["rows"]
    assert [row["key"] for row in top] == ["top"]
    assert top[0]["items"][0]["vod_name"] == "老友记"
