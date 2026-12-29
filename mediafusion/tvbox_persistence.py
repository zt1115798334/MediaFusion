"""TVBox config fetch and metadata normalization; never executes Spider code."""
from __future__ import annotations

import asyncio
import json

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
    result = []
    raw_sites = payload.get("sites", [])
    for parsed, item in zip(sites, (entry for entry in raw_sites if isinstance(entry, dict))):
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
            "raw_json": json.dumps(item, ensure_ascii=False, separators=(",", ":")),
        })
    return {
        "config_name": str(payload.get("name") or payload.get("title") or "").strip(),
        "sites": result,
    }


async def fetch_tvbox_document(url: str, timeout: float = 20) -> dict:
    await asyncio.to_thread(_validate_public_url, url)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        response = await client.get(url, headers={"User-Agent": "MediaFusion/0.4"})
        response.raise_for_status()
        document = parse_tvbox_document(response.text, url)
        for site in document["sites"]:
            if not site["supported"]:
                continue
            try:
                await asyncio.to_thread(_validate_public_url, site["api"])
            except ValueError as exc:
                site["supported"] = False
                site["reason"] = f"API 地址不可采集：{exc}"
        return document
