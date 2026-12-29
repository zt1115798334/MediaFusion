import httpx
import pytest
from mediafusion.artwork import ArtworkCache

@pytest.mark.asyncio
async def test_artwork_is_cached_locally(tmp_path,monkeypatch):
    async def handler(request):
        assert request.url.host=="image.tmdb.org"
        return httpx.Response(200,headers={"content-type":"image/jpeg"},content=b"fake-image")
    original=httpx.AsyncClient
    class Client:
        def __init__(self,**kwargs):
            kwargs["transport"]=httpx.MockTransport(handler)
            self.client=original(**kwargs)
        async def __aenter__(self):return self.client
        async def __aexit__(self,*args):await self.client.aclose()
    monkeypatch.setattr(httpx,"AsyncClient",Client)
    cache=ArtworkCache(tmp_path)
    path=await cache.cache_tmdb_image("/abc123.jpg","w500")
    assert path.startswith("/artwork/") and len(list(tmp_path.iterdir()))==1
    assert await cache.cache_tmdb_image("/abc123.jpg","w500")==path

 
def test_cache_stats_and_cleanup_respects_age_and_size(tmp_path):
    import os
    import time

    cache = ArtworkCache(tmp_path, max_cache_bytes=7)
    old = tmp_path / "old.jpg"
    recent = tmp_path / "recent.png"
    newest = tmp_path / "newest.webp"
    old.write_bytes(b"1234")
    recent.write_bytes(b"1234")
    newest.write_bytes(b"1234")
    now = time.time()
    os.utime(old, (now - 10 * 86400, now - 10 * 86400))
    os.utime(recent, (now - 2 * 86400, now - 2 * 86400))
    os.utime(newest, (now, now))
    assert cache.cache_stats()["bytes"] == 12
    result = cache.cleanup(max_age_days=5)
    assert result["removed_files"] == 2
    assert result["removed_bytes"] == 8
    assert result["files"] == 1 and result["bytes"] == 4
    assert newest.exists() and not old.exists() and not recent.exists()


def test_cleanup_does_not_follow_symlinks_or_remove_non_images(tmp_path):
    cache = ArtworkCache(tmp_path, max_cache_bytes=0)
    text_file = tmp_path / "notes.txt"
    text_file.write_text("keep")
    image = tmp_path / "poster.jpg"
    image.write_bytes(b"image")
    link = tmp_path / "linked.jpg"
    try:
        link.symlink_to(image)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    result = cache.cleanup(max_age_days=0)
    assert result["removed_files"] == 1
    assert text_file.exists() and not image.exists() and link.is_symlink()
