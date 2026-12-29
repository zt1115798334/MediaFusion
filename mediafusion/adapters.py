from dataclasses import dataclass
from urllib.parse import urljoin
import httpx

@dataclass(slots=True)
class CatalogItem:
    external_id: str
    title: str
    category: str = ""
    year: int | None = None
    poster: str | None = None
    detail_url: str | None = None
    play_url: str | None = None

class TVBoxJSONAdapter:
    """Common TVBox/MacCMS JSON VOD API adapter (ac=list&pg=N)."""
    def __init__(self, base_url: str, timeout: float = 20):
        self.base_url, self.timeout = base_url, timeout

    async def fetch_page(self, page: int = 1) -> list[CatalogItem]:
        sep = "&" if "?" in self.base_url else "?"
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
            response = await client.get(f"{self.base_url}{sep}ac=list&pg={max(1,page)}",
                                        headers={"User-Agent":"MediaFusion/0.1"})
            response.raise_for_status()
            payload = response.json()
        rows = payload.get("list", []) if isinstance(payload, dict) else []
        if not isinstance(rows, list):
            raise ValueError("JSON field 'list' must be an array")
        items=[]
        for row in rows:
            if not isinstance(row, dict): continue
            external_id=row.get("vod_id") or row.get("id")
            title=row.get("vod_name") or row.get("name")
            if external_id is None or not title: continue
            raw_year=row.get("vod_year") or row.get("year")
            try: year=int(str(raw_year)[:4]) if raw_year else None
            except (TypeError,ValueError): year=None
            pic=row.get("vod_pic") or row.get("pic")
            detail=row.get("vod_detail") or row.get("detail_url")
            play=row.get("vod_play_url") or row.get("play_url")
            items.append(CatalogItem(str(external_id),str(title).strip(),
                str(row.get("type_name") or row.get("type") or ""),year,
                urljoin(self.base_url,str(pic)) if pic else None,
                urljoin(self.base_url,str(detail)) if detail else None,
                str(play) if play else None))
        return items
