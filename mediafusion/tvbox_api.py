"""TVBox / MacCMS-compatible VOD API.

A single endpoint that a stock (or lightly patched) TVBox client can point at:

    <host>/api/v1/tvbox/vod?ac=list&pg=1
    <host>/api/v1/tvbox/vod?ac=detail&ids=12,13
    <host>/api/v1/tvbox/vod?ac=list&wd=流浪地球&pg=1
    <host>/api/v1/tvbox/vod?ac=list&t=1&pg=1

Everything MediaFusion has already scraped (TMDB metadata, cached artwork, and the
per-source ``vod_play_url`` it stores on collection) is mapped onto the VOD schema
TVBox expects, so the client only needs one api URL.
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from mediafusion.models import Media, SourceItem

router = APIRouter()

# Category ids exposed to the client. 1/2 are the two media types MediaFusion keeps,
# 3 is the "everything, newest first" bucket TVBox opens by default.
CATEGORIES = [(1, "电影", "movie"), (2, "剧集", "tv"), (3, "全部", "")]
CATEGORY_BY_KEY = {str(key): media_type for key, _name, media_type in CATEGORIES}


def _get_db():
    from mediafusion.api import get_db

    yield from get_db()


def _join_list(raw: str | None, limit: int = 8) -> str:
    """Render a JSON-encoded list column (genres/cast) as a plain joined string."""
    if not raw:
        return ""
    try:
        values = json.loads(raw)
    except (TypeError, ValueError):
        return str(raw)
    if not isinstance(values, list):
        return str(raw)
    return "、".join(str(item) for item in values[:limit] if item)


def _absolute(request: Request, path: str | None) -> str:
    if not path:
        return ""
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return str(request.base_url).rstrip("/") + path


def _remarks(media: Media) -> str:
    if media.enrichment_status != "matched":
        return {"pending": "待刮削", "review": "待复核", "failed": "未匹配"}.get(
            media.enrichment_status, "待刮削")
    if media.vote_average:
        return f"TMDB {media.vote_average:.1f}"
    return "已匹配"


def _type_name(media: Media) -> str:
    return _join_list(media.genres) or ("电影" if media.media_type == "movie" else "剧集")


def _play_payload(request: Request, media: Media) -> tuple[str, str]:
    """Build ``vod_play_from`` / ``vod_play_url`` from the stored source items.

    Each collected site becomes one play line. ``$$$`` separates lines on both
    fields and the order must match one-to-one, which is what TVBox's parser
    expects. Sites that only expose a detail page get a fallback line pointing at
    the CMS ``ac=detail`` call instead of a bare m3u8.
    """
    lines_from: list[str] = []
    lines_url: list[str] = []
    for item in sorted(media.sources, key=lambda row: (row.source_id, row.id)):
        play = (item.play_url or "").strip()
        if not play:
            base = (item.source.base_url if item.source else "").strip()
            if not base:
                continue
            separator = "&" if "?" in base else "?"
            play = f"正片${base}{separator}ac=detail&ids={item.external_id}"
        lines_from.append((item.source.name if item.source else "") or f"源{item.source_id}")
        lines_url.append(play)
    return ("$" * 3).join(lines_from), ("$" * 3).join(lines_url)


def _vod_row(request: Request, media: Media, detail: bool = False) -> dict:
    row = {
        "vod_id": media.id,
        "vod_name": media.title,
        "vod_pic": _absolute(request, media.poster_path or media.backdrop_path),
        "vod_year": str(media.year) if media.year else "",
        "type_name": _type_name(media),
        "vod_remarks": _remarks(media),
        "vod_score": f"{media.vote_average:.1f}" if media.vote_average else "",
        "vod_lang": "",
        "vod_area": _join_list(media.production_countries, 3),
    }
    if detail:
        play_from, play_url = _play_payload(request, media)
        row.update({
            "vod_content": media.overview or "",
            "vod_tag": "",
            "vod_actor": _join_list(media.cast, 6),
            "vod_director": media.director or "",
            "vod_total": 0,
            "vod_serial": "",
            "vod_tv": "",
            "vod_pubdate": media.enriched_at.strftime("%Y-%m-%d")
            if isinstance(media.enriched_at, datetime) else "",
            "vod_play_from": play_from,
            "vod_play_url": play_url,
            "vod_duration": f"{media.runtime}分钟" if media.runtime else "",
            "vod_blurb": media.tagline or "",
        })
    return row


def _parse_ids(raw: str | None) -> list[int]:
    if not raw:
        return []
    found = re.split(r"[,\s]+", raw.strip())
    return [int(token) for token in found if token.isdigit()][:100]


def _media_type_for(t: str | None) -> str | None:
    if not t:
        return None
    key = str(t).strip().lower()
    if key in CATEGORY_BY_KEY:
        return CATEGORY_BY_KEY[key] or None
    if key in {"movie", "tv"}:
        return key
    return None


@router.get("/tvbox/vod")
def tvbox_vod(
    request: Request,
    ac: str = Query("list", description="list | detail"),
    pg: int = Query(1, description="1-based page number"),
    wd: str | None = Query(None, description="search keyword"),
    t: str | None = Query(None, description="category id: 1 movie, 2 tv, 3 all"),
    ids: str | None = Query(None, description="comma separated media ids for ac=detail"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(_get_db),
):
    action = (ac or "list").strip().lower()
    if action == "detail" or ids:
        wanted = _parse_ids(ids)
        if not wanted:
            return {"page": 1, "pagecount": 1, "limit": 0, "total": 0, "list": []}
        rows = db.scalars(
            select(Media).options(
                selectinload(Media.sources).selectinload(SourceItem.source)
            ).where(Media.id.in_(wanted))
        ).all()
        ordered = {row.id: row for row in rows}
        row_list = [_vod_row(request, ordered[media_id], detail=True)
                    for media_id in wanted if media_id in ordered]
        return {"page": 1, "pagecount": 1, "limit": len(row_list),
                "total": len(row_list), "list": row_list}

    stmt = select(Media)
    media_type = _media_type_for(t)
    if media_type:
        stmt = stmt.where(Media.media_type == media_type)
    if wd and wd.strip():
        term = wd.strip()
        stmt = stmt.where(or_(Media.title.ilike(f"%{term}%"),
                              Media.original_title.ilike(f"%{term}%")))
    stmt = stmt.order_by(Media.id.desc())
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    page = max(1, int(pg or 1))
    rows = db.scalars(stmt.limit(limit).offset((page - 1) * limit)).all()
    pagecount = max(1, math.ceil(total / limit)) if total else 1
    return {
        "page": page,
        "pagecount": pagecount,
        "limit": limit,
        "total": total,
        "list": [_vod_row(request, media) for media in rows],
    }


@router.get("/tvbox/classes")
def tvbox_classes():
    """Category list the client can use to build its filter tabs."""
    return {"class": [{"type_id": key, "type_name": name} for key, name, _ in CATEGORIES]}


@router.get("/tvbox/config")
def tvbox_config(request: Request):
    """Ready-to-paste TVBox site block pointing at this MediaFusion instance."""
    api = _absolute(request, "/api/v1/tvbox/vod")
    origin = str(request.base_url).rstrip("/")
    return {
        "sites": [
            {"key": "mediafusion", "name": "MediaFusion 海报墙", "type": 1,
             "api": api, "searchable": 1, "quickSearch": 1, "filterable": 1, "ext": ""},
            {"key": "mediafusion_search", "name": "MediaFusion 搜索", "type": 3,
             "api": api, "searchable": 1, "quickSearch": 1, "filterable": 0, "ext": ""},
        ],
        "walls": [{"name": "MediaFusion", "url": f"{origin}/artwork"}],
        "categories": [{"type_id": key, "type_name": name} for key, name, _ in CATEGORIES],
    }
