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
