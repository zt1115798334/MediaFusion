"""Poster cache proxy: resize, disk reuse, referer spoofing, failure guards."""
import io

import httpx
import pytest
from PIL import Image
from starlette.requests import Request

from mediafusion.image_proxy import ImageCache, ImageProxyError, proxied_url
from mediafusion.tvbox_api import _image


def png_bytes(width: int, height: int, color=(120, 40, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def request_scope(url: str = "http://testserver/") -> Request:
    return Request({
        "type": "http", "method": "GET", "scheme": "http", "path": "/",
        "root_path": "", "query_string": b"", "headers": [],
        "server": ("testserver", 80), "client": ("127.0.0.1", 1), "app": None,
    })


async def test_resizes_once_then_serves_from_disk(tmp_path):
    """A 1000×1500 source becomes a 480×720 JPEG, and only fetched once."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=png_bytes(1000, 1500),
                              headers={"content-type": "image/png"})

    cache = ImageCache(tmp_path, transport=httpx.MockTransport(handler))
    first = await cache.get("https://pic.example.com/a.png", 480)
    second = await cache.get("https://pic.example.com/a.png", 480)

    assert first == second and first.is_file()
    with Image.open(first) as image:
        assert image.format == "JPEG"
        assert image.width == 480 and image.height == 720, "aspect ratio is preserved"
    assert len(calls) == 1, "a cache hit must not touch the network"
    assert cache.cache_stats()["hits"] == 1


async def test_sends_same_origin_referer_to_defeat_hotlink_protection(tmp_path):
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["referer"] = request.headers.get("referer", "")
        seen["ua"] = request.headers.get("user-agent", "")
        return httpx.Response(200, content=png_bytes(400, 600),
                              headers={"content-type": "image/jpeg"})

    cache = ImageCache(tmp_path, transport=httpx.MockTransport(handler))
    await cache.get("https://cdn.example.net/wp/2024/poster.jpg", 480)

    assert seen["referer"] == "https://cdn.example.net/"
    assert "Mozilla" in seen["ua"], "some CDNs reject the default httpx UA"


async def test_small_sources_are_not_upscaled(tmp_path):
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=png_bytes(200, 300),
                              headers={"content-type": "image/png"})

    cache = ImageCache(tmp_path, transport=httpx.MockTransport(handler))
    path = await cache.get("https://pic.example.com/small.png", 480)
    with Image.open(path) as image:
        assert image.width == 200, "upscaling would only waste TV decode budget"


async def test_referer_is_dropped_when_the_source_refuses_it(tmp_path):
    """Some CDNs answer 403/422 to any referer and only serve a bare request."""
    referers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        referer = request.headers.get("referer")
        referers.append(referer or "")
        if referer:
            return httpx.Response(422, content=b"no hotlinking")
        return httpx.Response(200, content=png_bytes(400, 600),
                              headers={"content-type": "image/png"})

    cache = ImageCache(tmp_path, transport=httpx.MockTransport(handler))
    result = await cache.get("https://pic.example.com/guarded.jpg", 480)

    assert result.is_file()
    assert referers == ["https://pic.example.com/", ""]


async def test_rejects_non_images_and_dangerous_sources(tmp_path):
    def html_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>nope</html>",
                              headers={"content-type": "text/html"})

    cache = ImageCache(tmp_path, transport=httpx.MockTransport(html_handler))
    with pytest.raises(ImageProxyError, match="not an image"):
        await cache.get("https://pic.example.com/a.jpg", 480)

    for url in ("file:///etc/passwd", "http://127.0.0.1:8000/x.jpg",
                "http://169.254.169.254/latest/meta-data/", "not-a-url"):
        with pytest.raises(ImageProxyError):
            await cache.get(url, 480)


async def test_private_hosts_are_configurable(tmp_path):
    cache = ImageCache(tmp_path, allow_private_hosts=False,
                       transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    with pytest.raises(ImageProxyError, match="private-network"):
        await cache.get("http://192.168.1.30:5244/poster.jpg", 480)


async def test_failures_are_negatively_cached(tmp_path):
    """A dead source is retried once, then skipped for a while instead of
    being re-fetched on every scroll."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(500, content=b"boom")

    cache = ImageCache(tmp_path, transport=httpx.MockTransport(handler))
    with pytest.raises(ImageProxyError):
        await cache.get("https://pic.example.com/dead.jpg", 480)
    assert len(calls) == 2, "one retry on a 5xx"
    with pytest.raises(ImageProxyError, match="failed recently"):
        await cache.get("https://pic.example.com/dead.jpg", 480)
    assert len(calls) == 2, "negative cache must not hit the network again"


async def test_cleanup_evicts_oldest_first_when_over_budget(tmp_path):
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=png_bytes(400, 600),
                              headers={"content-type": "image/png"})

    cache = ImageCache(tmp_path, max_cache_bytes=0, transport=httpx.MockTransport(handler))
    for name in ("a", "b", "c"):
        await cache.get(f"https://pic.example.com/{name}.png", 480)
    stats = cache.cleanup(max_age_days=0, max_bytes=1024)
    assert stats["bytes"] <= 1024 and stats["removed_files"] >= 1
    assert stats["files"] == len(list(tmp_path.glob("*.jpg")))


def test_proxied_url_round_trips_the_source():
    proxy = proxied_url("http://192.168.1.11:18091/", "https://pic.example.com/a b.jpg?a=1&b=2", 480)
    assert proxy.startswith("http://192.168.1.11:18091/api/v1/img?w=480&u=")
    encoded = proxy.split("u=", 1)[1]
    from urllib.parse import unquote
    assert unquote(encoded) == "https://pic.example.com/a b.jpg?a=1&b=2"


def test_local_artwork_stays_local_but_remote_posters_route_through_proxy():
    request = request_scope()
    assert _image(request, "/artwork/a.jpg", 480) == "http://testserver/artwork/a.jpg"
    remote = _image(request, "https://pic.example.com/x.jpg", 480)
    assert remote.startswith("http://testserver/api/v1/img?w=480")
    assert _image(request, None, 480) == ""
