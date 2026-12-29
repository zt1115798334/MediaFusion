from dataclasses import dataclass
from sqlalchemy import select
from sqlalchemy.orm import Session
from mediafusion.models import Media
from mediafusion.normalizers import normalize_title

@dataclass(frozen=True, slots=True)
class Match:
    media: Media | None
    needs_review: bool = False

def find_match(session: Session,title: str,media_type: str,year: int | None) -> Match:
    key=normalize_title(title)
    if not key: return Match(None)
    exact=session.scalar(select(Media).where(Media.normalized_title==key,
        Media.media_type==media_type,Media.year==year).limit(1))
    if exact: return Match(exact)
    candidates=session.scalars(select(Media).where(Media.normalized_title==key,
        Media.media_type==media_type).limit(5)).all()
    return Match(None,bool(candidates))
