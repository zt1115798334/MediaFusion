"""TVBox / MacCMS-compatible VOD API.

A single endpoint a TVBox client can point at. The contract implemented here is
the one **TVBoxOSC actually calls** (checked against
``CatVodTVOfficial-TVBoxOSC`` ``SourceViewModel``):

    GET  <api>                       home: {"class":[...], "list":[newest]}
    GET  <api>?ac=detail&t=1&pg=2    category page
    GET  <api>?wd=流浪地球&ac=detail   search
    GET  <api>?ac=detail&ids=12,13    detail (play lines live here)

Note the client sends ``ac=detail`` for category pages and search too, so only a
request that carries ``ids`` is treated as a detail lookup.
"""
from __future__ import annotations

import json
import math
import re

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from mediafusion.image_proxy import proxied_url
from mediafusion.models import Media, SourceItem

router = APIRouter()

# type_id values exposed through the ``class`` payload. 1/2 are the media types
# MediaFusion keeps, 3 is "everything, newest first".
CATEGORIES = [(1, "电影", "movie"), (2, "剧集", "tv"), (3, "全部", "")]
CATEGORY_BY_KEY = {str(key): media_type for key, _name, media_type in CATEGORIES}

# Poster-wall rows served by /tvbox/wall: (key, title, media_type, order)
WALL_ROWS = [
    ("latest", "最新入库", "", "newest"),
    ("movie", "电影", "movie", "newest"),
    ("tv", "剧集", "tv", "newest"),
    ("top", "高分片单", "", "score"),
]


def _get_db():
    from mediafusion.api import get_db

    yield from get_db()


def _classes() -> list[dict]:
    """``class`` block: TVBoxOSC parses this into its home category tabs."""
    return [{"type_id": str(key), "type_name": name} for key, name, _ in CATEGORIES]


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


def _image(request: Request, path: str | None, width: int) -> str:
    """Resolve a poster field to something a TV box can render cheaply.

    Local artwork already lives on this host (``/artwork/<hash>.jpg``), so it is
    served as-is. Remote CMS posters are wrapped into the cache proxy: the box
    then downloads one pre-sized JPEG from the LAN instead of a 1–2 MB, often
    hotlink-protected original from the source site.
    """
    if not path:
        return ""
    if path.startswith("http://") or path.startswith("https://"):
        return proxied_url(str(request.base_url), path, width)
    return _absolute(request, path)


POSTER_WIDTH = 480
BACKDROP_WIDTH = 780


def _remarks(media: Media) -> str:
    if media.enrichment_status != "matched":
        return {"pending": "待刮削", "review": "待复核", "failed": "未匹配",
               "nomatch": "TMDB 未收录"}.get(
            media.enrichment_status, "待刮削")
    if media.vote_average:
        return f"TMDB {media.vote_average:.1f}"
    return "已匹配"


def _type_name(media: Media) -> str:
    return _join_list(media.genres) or ("电影" if media.media_type == "movie" else "剧集")


def _play_payload(request: Request, media: Media) -> tuple[str, str]:
    """Build ``vod_play_from`` / ``vod_play_url`` from the stored source items.

    One collected site = one play line; ``$$$`` separates lines on both fields and
    the order must match one-to-one. Sites that only expose a detail page fall back
    to the CMS ``ac=detail&ids=`` call so the player can still resolve it.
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
        "vod_pic": _image(request, media.poster_path or media.backdrop_path, POSTER_WIDTH),
        # 横版剧照：TV 端沉浸式背景用它，CMS 源本身给不出来
        "vod_backdrop": _image(request, media.backdrop_path, BACKDROP_WIDTH),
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
            if getattr(media, "enriched_at", None) else "",
            "vod_play_from": play_from,
            "vod_play_url": play_url,
            "vod_duration": f"{media.runtime}分钟" if media.runtime else "",
            "vod_blurb": media.tagline or "",
        })
    return row


def _parse_ids(raw: str | None) -> list[int]:
    if not raw:
        return []
    return [int(token) for token in re.split(r"[,\s]+", raw.strip()) if token.isdigit()][:100]


def _media_type_for(t: str | None) -> str | None:
    if not t:
        return None
    key = str(t).strip().lower()
    if key in CATEGORY_BY_KEY:
        return CATEGORY_BY_KEY[key] or None
    if key in {"movie", "tv"}:
        return key
    return None


def _envelope(page: int, pagecount: int, limit: int, total: int, rows: list[dict]) -> dict:
    """CMS envelope. ``limit`` stays a string because TVBoxOSC parses it via Integer.parseInt."""
    return {"code": 1, "msg": "数据列表", "page": page, "pagecount": pagecount,
            "limit": str(limit), "total": total, "class": _classes(), "list": rows}


@router.get("/tvbox/vod")
def tvbox_vod(
    request: Request,
    ac: str = Query("", description="detail; anything else is treated as list"),
    pg: int = Query(1, description="1-based page number"),
    wd: str | None = Query(None, description="search keyword"),
    t: str | None = Query(None, description="category id: 1 movie, 2 tv, 3 all"),
    ids: str | None = Query(None, description="comma separated media ids for detail"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(_get_db),
):
    action = (ac or "").strip().lower()
    wanted = _parse_ids(ids)
    if wanted:
        rows = db.scalars(
            select(Media).options(
                selectinload(Media.sources).selectinload(SourceItem.source)
            ).where(Media.id.in_(wanted))
        ).all()
        ordered = {row.id: row for row in rows}
        payload_rows = [_vod_row(request, ordered[media_id], detail=True)
                        for media_id in wanted if media_id in ordered]
        return _envelope(1, 1, len(payload_rows), len(payload_rows), payload_rows)

    keyword = (wd or "").strip()
    category = (t or "").strip().lower()
    home_mode = action in {"", "home"} and not keyword and not category
    if category == "my0":
        # TVBox's "我的" tab is backed by the client's own collect database.
        return _envelope(1, 1, limit, 0, [])

    stmt = select(Media)
    media_type = _media_type_for(t)
    if media_type:
        stmt = stmt.where(Media.media_type == media_type)
    if keyword:
        stmt = stmt.where(or_(Media.title.ilike(f"%{keyword}%"),
                              Media.original_title.ilike(f"%{keyword}%")))
    if home_mode:
        # keep the home shelf usable: only scraped rows, and carry play lines so a
        # poster can be opened straight from the home screen
        stmt = stmt.options(selectinload(Media.sources).selectinload(SourceItem.source))
        stmt = stmt.where(Media.enrichment_status == "matched")
    stmt = stmt.order_by(Media.id.desc())
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    page = max(1, int(pg or 1))
    rows = db.scalars(stmt.limit(limit).offset((page - 1) * limit)).all()
    pagecount = max(1, math.ceil(total / limit)) if total else 1
    return _envelope(page, pagecount, limit, total,
                     [_vod_row(request, media, detail=home_mode) for media in rows])


@router.get("/tvbox/classes")
def tvbox_classes():
    """Category list as a standalone endpoint (handy for client debugging)."""
    return {"class": _classes()}


def _wall_shelf(db: Session, request: Request, media_type: str, order: str, limit: int) -> list[dict]:
    stmt = select(Media).options(
        selectinload(Media.sources).selectinload(SourceItem.source)
    ).where(Media.enrichment_status == "matched")
    if media_type:
        stmt = stmt.where(Media.media_type == media_type)
    if order == "score":
        stmt = stmt.where(Media.vote_average.is_not(None)).order_by(
            Media.vote_average.desc(), Media.vote_count.desc(), Media.id.desc())
    else:
        stmt = stmt.order_by(Media.id.desc())
    # detail=True so the wall carries play lines: a card tapped on the TV wall can
    # open the detail screen without a second round trip.
    return [_vod_row(request, media, detail=True) for media in db.scalars(stmt.limit(limit)).all()]


@router.get("/tvbox/wall")
def tvbox_wall(
    request: Request,
    limit: int = Query(18, ge=1, le=40, description="items per shelf"),
    rows: str | None = Query(None, description="comma separated shelf keys: latest,movie,tv,top"),
    db: Session = Depends(_get_db),
):
    """Whole poster wall in one round trip.

    TV boxes are weak and each extra request costs a visible pause, so the client
    asks once and renders every shelf from this payload.
    """
    wanted = {token.strip() for token in (rows or "").split(",") if token.strip()}
    shelves = []
    for key, title, media_type, order in WALL_ROWS:
        if wanted and key not in wanted:
            continue
        items = _wall_shelf(db, request, media_type, order, limit)
        if not items:
            continue
        shelves.append({"key": key, "title": title, "count": len(items), "items": items})
    return {"code": 1, "msg": "影视墙", "classes": _classes(), "rows": shelves}


@router.get("/tvbox/config")
def tvbox_config(request: Request):
    """Ready-to-paste TVBox config pointing at this MediaFusion instance.

    Only a ``type: 1`` CMS site is emitted: forks resolve higher types as jar/JS/Python
    runtimes, which a plain HTTP VOD endpoint is not. Empty live/parse/rule blocks are
    included under both key spellings in use (``lives``/``pars`` vs ``wall``/``parses``)
    so either fork accepts the file as-is.
    """
    site = {"key": "mediafusion", "name": "MediaFusion 海报墙", "type": 1,
            "api": _absolute(request, "/api/v1/tvbox/vod"),
            "searchable": 1, "quickSearch": 1, "filterable": 0, "ext": "",
            "categories": [name for _key, name, _type in CATEGORIES]}
    return {
        "sites": [site],
        "lives": [],
        "wall": [],
        "pars": [],
        "parses": [],
        "flags": [],
        "rules": [],
        "ads": [],
        "doh": [],
        "categories": _classes(),
        # poster cache proxy: clients that understand it (CineWall) wrap every
        # CMS poster through it; TVBox forks simply ignore the extra key.
        "imgProxy": _absolute(request, "/api/v1/img?w=480&u="),
        "imgProxyWidth": POSTER_WIDTH,
        "imgProxyBackdropWidth": BACKDROP_WIDTH,
    }
