from tests.test_tvbox_api import build_client

c = build_client()
wall = c.get("/api/v1/tvbox/wall?limit=2").json()
print("shelves:", [(r["key"], r["title"], r["count"]) for r in wall["rows"]])
movie_shelf = next(r for r in wall["rows"] if r["key"] == "movie")
item = movie_shelf["items"][0]
print("movie item:", item["vod_name"], "| backdrop:", item["vod_backdrop"],
      "| pic:", item["vod_pic"])
print("play lines:", item["vod_play_from"], "->", item["vod_play_url"][:60])
print("score/area/overview:", item["vod_score"], item["vod_area"], item["vod_content"][:12])
print("filtered:", [r["key"] for r in c.get("/api/v1/tvbox/wall?rows=top").json()["rows"]])
