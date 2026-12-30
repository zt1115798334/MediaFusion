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

    def seed():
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

    seed()
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")

    def override():
        yield session

    app.dependency_overrides[_get_db] = override
    return TestClient(app)


def test_list_page_returns_tvbox_envelope():
    client = build_client()
    payload = client.get("/api/v1/tvbox/vod", params={"ac": "list", "pg": 1, "limit": 2}).json()
    assert payload["total"] == 3 and payload["pagecount"] == 2 and payload["page"] == 1
    assert [row["vod_id"] for row in payload["list"]] == [3, 2], "newest media first"
    full = client.get("/api/v1/tvbox/vod", params={"limit": 3}).json()
    assert len(full["list"]) == 3 and full["pagecount"] == 1
    item = next(row for row in full["list"] if row["vod_id"] == 1)
    assert item["vod_pic"] == "http://testserver/artwork/a.jpg"
    assert item["type_name"] == "科幻、灾难"
    assert item["vod_year"] == "2019"
    assert item["vod_remarks"] == "TMDB 6.8"


def test_page_two_uses_offset():
    client = build_client()
    payload = client.get("/api/v1/tvbox/vod", params={"pg": 2, "limit": 2}).json()
    assert [row["vod_id"] for row in payload["list"]] == [1]


def test_search_matches_title_and_original_title():
    client = build_client()
    by_chinese = client.get("/api/v1/tvbox/vod", params={"wd": "流浪"}).json()
    assert [row["vod_name"] for row in by_chinese["list"]] == ["流浪地球"]
    by_english = client.get("/api/v1/tvbox/vod", params={"wd": "Friends"}).json()
    assert [row["vod_name"] for row in by_english["list"]] == ["老友记"]


def test_category_filter():
    client = build_client()
    movies = client.get("/api/v1/tvbox/vod", params={"t": 1}).json()
    assert {row["vod_id"] for row in movies["list"]} == {1, 3}
    series = client.get("/api/v1/tvbox/vod", params={"t": 2}).json()
    assert [row["vod_id"] for row in series["list"]] == [2]
    everything = client.get("/api/v1/tvbox/vod", params={"t": 3}).json()
    assert everything["total"] == 3


def test_detail_builds_play_lines_with_fallback():
    client = build_client()
    payload = client.get("/api/v1/tvbox/vod",
                         params={"ac": "detail", "ids": "1"}).json()
    assert payload["total"] == 1
    row = payload["list"][0]
    assert row["vod_name"] == "流浪地球"
    assert row["vod_actor"] == "吴京、屈楚萧"
    assert row["vod_director"] == "郭帆"
    assert row["vod_content"] == "太阳即将毁灭"
    assert row["vod_play_from"] == "量子资源$$$非凡资源"
    lines = row["vod_play_url"].split("$" * 3)
    assert len(lines) == 2, "one play line per source, order must match vod_play_from"
    assert lines[0] == "正片$https://q.com/play/8801.m3u8"
    assert lines[1] == "正片$https://f.com/api.php/provide/vod?ac=detail&ids=9902"


def test_detail_keeps_requested_id_order_and_ignores_unknown_ids():
    client = build_client()
    payload = client.get("/api/v1/tvbox/vod",
                         params={"ac": "detail", "ids": "3,1,999"}).json()
    assert [row["vod_id"] for row in payload["list"]] == [3, 1]


def test_classes_and_config_endpoints():
    client = build_client()
    classes = client.get("/api/v1/tvbox/classes").json()
    assert [row["type_id"] for row in classes["class"]] == [1, 2, 3]
    config = client.get("/api/v1/tvbox/config").json()
    api = config["sites"][0]["api"]
    assert api == "http://testserver/api/v1/tvbox/vod"
    assert config["sites"][0]["searchable"] == 1
