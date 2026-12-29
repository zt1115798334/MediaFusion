"""Safe, non-executing inspection of TVBox Spider JAR artifacts."""
from __future__ import annotations
import asyncio
import hashlib
import os
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from mediafusion.tvbox_config import _validate_public_url

MAX_JAR_BYTES = 40 * 1024 * 1024
MAX_UNPACKED_BYTES = 256 * 1024 * 1024
MAX_ZIP_ENTRIES = 25_000
MAX_CLASS_BYTES = 8 * 1024 * 1024


def inspect_spider_jar_file(path: Path, site_api: str) -> dict:
    expected_name = site_api.removeprefix("csp_").strip()
    expected_class = (
        "com/github/catvod/spider/" + expected_name.replace(".", "/") + ".class"
        if expected_name else ""
    )
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ZIP_ENTRIES:
            raise ValueError("JAR 条目数量超过安全限制")
        if sum(item.file_size for item in entries) > MAX_UNPACKED_BYTES:
            raise ValueError("JAR 解压后体积超过安全限制")
        class_entries = [item for item in entries if item.filename.endswith(".class") and not item.is_dir()]
        spider_classes = [
            item.filename for item in class_entries
            if item.filename.startswith("com/github/catvod/spider/")
        ]
        android_refs: set[str] = set()
        host_api_reference = False
        scanned = 0
        for item in class_entries:
            if item.file_size > MAX_CLASS_BYTES:
                continue
            scanned += item.file_size
            if scanned > MAX_UNPACKED_BYTES:
                raise ValueError("JAR 类文件扫描体积超过安全限制")
            data = archive.read(item)
            if b"android/" in data:
                android_refs.add("android")
            if b"androidx/" in data:
                android_refs.add("androidx")
            if b"dalvik/" in data:
                android_refs.add("dalvik")
            if b"com/github/catvod/crawler/Spider" in data:
                host_api_reference = True
        expected_found = expected_class in archive.namelist() if expected_class else False
        if android_refs:
            compatibility = "android_host_required"
            summary = "发现 Android/Dalvik 类引用；普通 Linux JVM 不具备完整宿主环境"
        elif expected_found and host_api_reference:
            compatibility = "pc_candidate"
            summary = "发现目标 Spider 类及 CatVod Spider API 引用，可进入隔离运行时兼容性验证"
        elif expected_found:
            compatibility = "needs_review"
            summary = "发现目标类，但未识别到预期 Spider 基类引用，需进一步检查"
        else:
            compatibility = "class_not_found"
            summary = "未找到按 csp_ 名称推导的 Spider 类，可能使用不同包名或 JAR 结构"
        return {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "file_size": path.stat().st_size,
            "class_count": len(class_entries),
            "spider_classes": sorted(spider_classes)[:200],
            "spider_class_count": len(spider_classes),
            "expected_class": expected_class,
            "expected_class_found": expected_found,
            "host_api_reference": host_api_reference,
            "android_references": sorted(android_refs),
            "compatibility": compatibility,
            "summary": summary,
            "executed": False,
            "warning": "静态检查只能判断结构线索，不代表 JAR 已能运行；本次没有加载或执行任何第三方类。",
        }


async def download_and_inspect_spider_jar(url: str, site_api: str, cache_dir: Path, timeout: float = 30) -> dict:
    parsed = urlsplit(url)
    if parsed.scheme != "https":
        raise ValueError("Spider JAR 必须使用 HTTPS 地址")
    await asyncio.to_thread(_validate_public_url, url)
    cache_dir.mkdir(parents=True, exist_ok=True)
    temp_file = tempfile.NamedTemporaryFile(prefix="jar-", suffix=".part", dir=cache_dir, delete=False)
    temp_path = Path(temp_file.name)
    temp_file.close()
    digest = hashlib.sha256()
    total = 0
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            async with client.stream("GET", url, headers={"User-Agent": "MediaFusion/0.4"}) as response:
                response.raise_for_status()
                content_length = response.headers.get("content-length")
                if content_length and int(content_length) > MAX_JAR_BYTES:
                    raise ValueError("Spider JAR 超过 40 MiB 下载限制")
                with temp_path.open("wb") as output:
                    async for chunk in response.aiter_bytes():
                        total += len(chunk)
                        if total > MAX_JAR_BYTES:
                            raise ValueError("Spider JAR 超过 40 MiB 下载限制")
                        digest.update(chunk)
                        output.write(chunk)
        if total == 0:
            raise ValueError("Spider JAR 文件为空")
        jar_path = cache_dir / f"{digest.hexdigest()}.jar"
        os.replace(temp_path, jar_path)
        result = await asyncio.to_thread(inspect_spider_jar_file, jar_path, site_api)
        result["download_url_host"] = parsed.hostname
        return result
    finally:
        temp_path.unlink(missing_ok=True)
