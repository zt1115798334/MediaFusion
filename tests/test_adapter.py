import httpx
import pytest
from mediafusion.adapters import TVBoxJSONAdapter

@pytest.mark.asyncio
async def test_tvbox_json_adapter(monkeypatch):
    real_async_client = httpx.AsyncClient
    async def handler(request):
        assert request.url.params["ac"]=="list" and request.url.params["pg"]=="2"
        return httpx.Response(200,json={"list":[{"vod_id":7,"vod_name":"测试片","vod_year":"2023","type_name":"电影"}]})
    class Client:
        def __init__(self,**kwargs):
            self.client=real_async_client(transport=httpx.MockTransport(handler),**kwargs)
        async def __aenter__(self):return self.client
        async def __aexit__(self,*args):await self.client.aclose()
    monkeypatch.setattr(httpx,"AsyncClient",Client)
    result=await TVBoxJSONAdapter("https://example.org/api.php").fetch_page(2)
    assert result[0].external_id=="7" and result[0].year==2023
