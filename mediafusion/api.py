from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy import func,select
from sqlalchemy.orm import Session,selectinload
from mediafusion.collector import collect_source
from mediafusion.database import SessionLocal
from mediafusion.enrichment import enrich_media
from mediafusion.models import Media,Source,SourceItem
from mediafusion.schemas import MediaDetailRead,MediaRead,SourceCreate,SourceRead
router=APIRouter()
def get_db():
    db=SessionLocal()
    try: yield db
    finally: db.close()
@router.get("/sources",response_model=list[SourceRead])
def list_sources(db:Session=Depends(get_db)):
    return db.scalars(select(Source).order_by(Source.id)).all()
@router.post("/sources",response_model=SourceRead,status_code=201)
def create_source(payload:SourceCreate,db:Session=Depends(get_db)):
    if db.scalar(select(Source).where(Source.name==payload.name)):
        raise HTTPException(409,"A source with this name already exists")
    row=Source(name=payload.name,base_url=str(payload.base_url),enabled=payload.enabled)
    db.add(row);db.commit();db.refresh(row);return row
@router.delete("/sources/{source_id}",status_code=204)
def delete_source(source_id:int,db:Session=Depends(get_db)):
    row=db.get(Source,source_id)
    if not row: raise HTTPException(404,"Source not found")
    db.delete(row);db.commit()
@router.post("/sources/{source_id}/collect")
async def collect(source_id:int,pages:int=Query(1,ge=1,le=100),db:Session=Depends(get_db)):
    row=db.get(Source,source_id)
    if not row: raise HTTPException(404,"Source not found")
    if not row.enabled: raise HTTPException(409,"Source is disabled")
    try: return await collect_source(db,row,pages)
    except Exception as exc:
        db.rollback();raise HTTPException(502,f"Catalog collection failed: {exc}") from exc
@router.get("/media",response_model=list[MediaRead])
def list_media(q:str|None=None,media_type:str|None=None,limit:int=Query(60,ge=1,le=200),offset:int=Query(0,ge=0),db:Session=Depends(get_db)):
    stmt=select(Media).order_by(Media.id.desc()).limit(limit).offset(offset)
    if q: stmt=stmt.where(Media.title.ilike(f"%{q}%"))
    if media_type in ("movie","tv"): stmt=stmt.where(Media.media_type==media_type)
    return db.scalars(stmt).all()
@router.get("/media/{media_id}",response_model=MediaDetailRead)
def media_detail(media_id:int,db:Session=Depends(get_db)):
    row=db.scalar(select(Media).options(selectinload(Media.sources).selectinload(SourceItem.source)).where(Media.id==media_id))
    if not row: raise HTTPException(404,"Media not found")
    return row
@router.post("/media/{media_id}/enrich")
async def enrich(media_id:int,db:Session=Depends(get_db)):
    row=db.get(Media,media_id)
    if not row: raise HTTPException(404,"Media not found")
    try:
        result=await enrich_media(db,row)
        return {"matched":result.matched,"tmdb_id":result.tmdb_id,"message":result.message}
    except RuntimeError as exc:
        raise HTTPException(503,str(exc)) from exc
    except Exception as exc:
        db.rollback();raise HTTPException(502,f"TMDB enrichment failed: {exc}") from exc
@router.get("/stats")
def stats(db:Session=Depends(get_db)):
    return {"media":db.scalar(select(func.count(Media.id))) or 0,
            "sources":db.scalar(select(func.count(Source.id))) or 0,
            "source_items":db.scalar(select(func.count(SourceItem.id))) or 0}
