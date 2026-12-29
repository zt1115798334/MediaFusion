import httpx
from mediafusion.config import get_settings

class TMDBProvider:
    """Optional TMDB search client. No key is required for core catalog collection."""
    def __init__(self,api_key:str|None=None):
        settings=get_settings();self.api_key=api_key if api_key is not None else settings.tmdb_api_key
        self.base_url=settings.tmdb_base_url.rstrip("/")
    async def search(self,title:str,year:int|None=None,media_type:str="movie")->dict|None:
        if not self.api_key:return None
        endpoint="tv" if media_type=="tv" else "movie"
        params={"api_key":self.api_key,"query":title}
        if year:params["first_air_date_year" if endpoint=="tv" else "year"]=year
        async with httpx.AsyncClient(timeout=15) as client:
            response=await client.get(f"{self.base_url}/search/{endpoint}",params=params)
            response.raise_for_status();results=response.json().get("results",[])
        return results[0] if results else None
