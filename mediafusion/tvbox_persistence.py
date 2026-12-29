"""TVBox config fetch and metadata normalization; never executes Spider code."""
from __future__ import annotations

import asyncio
import json
from urllib.parse import urljoin, urlsplit

import httpx

from mediafusion.tvbox_config import (
    _remove_trailing_commas,
    _strip_json_comments,
    _validate_public_url,
    parse_tvbox_config,
)


def parse_tvbox_document(raw: str, config_url: str = "") -> dict:
    sites = parse_tvbox_config(raw)
    payload = json.loads(_remove_trailing_commas(_strip_json_comments(raw.lstrip("\ufeff"))))
    top_spider = str(payload.get("spider") or "").strip() or None
    resolved_spider = urljoin(config_url, top_spider) if top_spider and config_url else top_spider
    result = []
    raw_sites = payload.get("sites", [])
    for parsed, item in zip(sites, (entry for entry in raw_sites if isinstance(entry, dict))):
        jar = str(item.get("jar") or top_spider or "").strip() or None
        if jar and config_url:
            jar = urljoin(config_url, jar)
        result.append({
            "key": parsed.key,
            "name": parsed.name,
            "site_type": parsed.site_type,
            "api": parsed.api,
            "searchable": parsed.searchable,
            "quick_search": parsed.quick_search,
            "filterable": parsed.filterable,
            "adapter": parsed.adapter,
            "supported": parsed.supported,
            "reason": parsed.reason,
            "ext_json": json.dumps(item["ext"], ensure_ascii=False) if "ext" in item else None,
            "jar_url": jar,
            "raw_json": json.dumps(item, ensure_ascii=False, separators=(",", ":")),
        })
    return {
        "config_name": str(payload.get("name") or payload.get("title") or "").strip(),
        "spider_url": resolved_spider,
        "sites": result,
    }


async def fetch_tvbox_document(url: str, timeout: float = 20) -> dict:
    await asyncio.to_thread(_validate_public_url, url)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        response = await client.get(url, headers={"User-Agent": "MediaFusion/0.4"})
        response.raise_for_status()
        document = parse_tvbox_document(response.text, url)
        for candidate in [document["spider_url"], *(site["jar_url"] for site in document["sites"])]:
            if candidate and urlsplit(candidate).scheme in {"http", "https"}:
                await asyncio.to_thread(_validate_public_url, candidate)
        for site in document["sites"]:
            if not site["supported"]:
                continue
            try:
                await asyncio.to_thread(_validate_public_url, site["api"])
            except ValueError as exc:
                site["supported"] = False
                site["reason"] = f"API 地址不可采集：{exc}"
        return document
