from sqlalchemy import select
from sqlalchemy.orm import Session
from mediafusion.adapters import TVBoxJSONAdapter
from mediafusion.config import get_settings
from mediafusion.deduplication import find_match
from mediafusion.models import Media,Source,SourceItem
from mediafusion.normalizers import normalize_title

async def collect_source(session:Session,source:Source,pages:int=1)->dict:
    adapter=TVBoxJSONAdapter(source.base_url,get_settings().http_timeout_seconds)
    stats={"pages":0,"fetched":0,"created":0,"linked":0,"skipped":0}
    for page in range(1,max(1,min(pages,100))+1):
        items=await adapter.fetch_page(page); stats["pages"]+=1
        if not items: break
        for item in items:
            stats["fetched"]+=1
            link=session.scalar(select(SourceItem).where(SourceItem.source_id==source.id,
                SourceItem.external_id==item.external_id))
            if link:
                link.source_title=item.title; link.detail_url=item.detail_url
                link.play_url=item.play_url; stats["skipped"]+=1; continue
            cat=item.category.casefold()
            kind="tv" if any(x in cat for x in ("电视剧","连续剧","tv","series")) else "movie"
            match=find_match(session,item.title,kind,item.year)
            media=match.media
            if media is None:
                media=Media(title=item.title,normalized_title=normalize_title(item.title),
                    media_type=kind,year=item.year,poster_path=item.poster)
                session.add(media); session.flush(); stats["created"]+=1
            session.add(SourceItem(source_id=source.id,media_id=media.id,
                external_id=item.external_id,source_title=item.title,detail_url=item.detail_url,
                play_url=item.play_url))
            stats["linked"]+=1
        session.commit()
    return stats
