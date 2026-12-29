from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy import select
from sqlalchemy.orm import Session
from mediafusion.database import SessionLocal
from mediafusion.models import Media,Source
from mediafusion.schemas import MediaRead,SourceCreate,SourceRead
from mediafusion.collector import collect_source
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
def list_media(q:str|None=None,limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0),db:Session=Depends(get_db)):
    stmt=select(Media).order_by(Media.id.desc()).limit(limit).offset(offset)
    if q: stmt=stmt.where(Media.title.ilike(f"%{q}%"))
    return db.scalars(stmt).all()
