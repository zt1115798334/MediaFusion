"""Parse TVBox configuration files without executing their Spider code."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

import httpx


@dataclass(slots=True)
class TVBoxSite:
    key: str
    name: str
    site_type: int
    api: str
    searchable: bool
    quick_search: bool
    filterable: bool
    adapter: str
    supported: bool
    reason: str


def _strip_json_comments(source: str) -> str:
    """Remove // and /* */ comments while preserving quoted strings."""
    output: list[str] = []
    i = 0
    in_string = False
    escaped = False
    while i < len(source):
        char = source[i]
        if in_string:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            i += 1
            continue
        if char == '"':
            in_string = True
            output.append(char)
            i += 1
            continue
        if source.startswith("//", i):
            end = source.find("\n", i)
            i = len(source) if end < 0 else end
            continue
        if source.startswith("/*", i):
            end = source.find("*/", i + 2)
            if end < 0:
                raise ValueError("TVBox 配置包含未闭合的块注释")
            i = end + 2
            continue
        output.append(char)
        i += 1
    return "".join(output)


def _remove_trailing_commas(source: str) -> str:
    output: list[str] = []
    in_string = False
    escaped = False
    for index, char in enumerate(source):
        if in_string:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            output.append(char)
        elif char == ",":
            lookahead = index + 1
            while lookahead < len(source) and source[lookahead].isspace():
                lookahead += 1
            if lookahead < len(source) and source[lookahead] in "}]":
                continue
            output.append(char)
        else:
            output.append(char)
    return "".join(output)


def parse_tvbox_config(raw: str) -> list[TVBoxSite]:
    cleaned = _remove_trailing_commas(_strip_json_comments(raw.lstrip("\ufeff")))
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"TVBox 配置不是有效 JSON：{exc.msg}") from exc
    if not isinstance(payload, dict):
        raise ValueError("TVBox 配置根节点必须是 JSON 对象")
    sites = payload.get("sites")
    if not isinstance(sites, list):
        raise ValueError("TVBox 配置缺少 sites 数组")
    result: list[TVBoxSite] = []
    seen: set[str] = set()
    for index, item in enumerate(sites):
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or f"site-{index}").strip()
        name = str(item.get("name") or key).strip()
        api = str(item.get("api") or "").strip()
        try:
            site_type = int(item.get("type", -1))
        except (TypeError, ValueError):
            site_type = -1
        if not key or key in seen:
            key = f"{key or 'site'}-{index}"
        seen.add(key)
        if site_type == 0:
            adapter, supported, reason = "live", False, "直播源不是影视目录接口"
        elif site_type == 1 and api.startswith(("http://", "https://")):
            adapter, supported, reason = "maccms_json", True, "标准 CMS HTTP API，可直接采集"
        elif site_type == 3 and api.lower().startswith("csp_"):
            adapter, supported, reason = "tvbox_spider", False, "需要 TVBox 客户端 Spider 运行环境，MediaFusion 暂不执行此类扩展"
        elif site_type == 3 and api.startswith(("http://", "https://")):
            adapter, supported, reason = "script_api", False, "HTTP 脚本/Drpy 接口需要专用运行时，不能按普通 CMS API 直接采集"
        elif api.startswith(("http://", "https://")):
            adapter, supported, reason = "unknown_http", False, f"暂不支持 TVBox type={site_type} 的接口协议"
        else:
            adapter, supported, reason = "unknown", False, "缺少可识别的 HTTP API 地址"
        result.append(TVBoxSite(
            key=key, name=name, site_type=site_type, api=api,
            searchable=bool(item.get("searchable", 0)),
            quick_search=bool(item.get("quickSearch", 0)),
            filterable=bool(item.get("filterable", 0)),
            adapter=adapter, supported=supported, reason=reason,
        ))
    return result


def _validate_public_url(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("配置地址必须是有效的 HTTP/HTTPS URL")
    host = parsed.hostname.rstrip(".").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        raise ValueError("不允许访问本机地址")
    try:
        address = ipaddress.ip_address(host)
        if not address.is_global:
            raise ValueError("不允许访问内网或保留 IP 地址")
        return
    except ValueError as exc:
        if "不允许访问" in str(exc):
            raise
    try:
        records = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except OSError as exc:
        raise ValueError(f"无法解析配置域名：{exc}") from exc
    for record in records:
        address = ipaddress.ip_address(record[4][0])
        if not address.is_global:
            raise ValueError("配置域名解析到了内网或保留 IP 地址")


async def fetch_tvbox_config(url: str, timeout: float = 20) -> list[TVBoxSite]:
    await asyncio.to_thread(_validate_public_url, url)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        response = await client.get(url, headers={"User-Agent": "MediaFusion/0.4"})
        response.raise_for_status()
        sites = parse_tvbox_config(response.text)
        for site in sites:
            if not site.supported:
                continue
            try:
                await asyncio.to_thread(_validate_public_url, site.api)
            except ValueError as exc:
                site.supported = False
                site.reason = f"API 地址不可采集：{exc}"
        return sites


def site_payload(site: TVBoxSite) -> dict:
    return asdict(site)
