"""On-disk poster cache proxy for poster-wall clients.

Why this exists: CMS source sites (饭太硬 / 多仓 type 1 APIs) hand out poster URLs
that are 1–2 MB, slow, and frequently hotlink-protected — a TV box has neither
the bandwidth nor the decode budget for that, and a phone/browser fetch with no
``Referer`` gets a 403.

Clients therefore stop loading the source image directly and ask this service:

    GET /api/v1/img?u=<url-encoded source poster>&w=480

The endpoint fetches once (browser UA + same-origin ``Referer``, which defeats
the usual hotlink rule), normalises the image to the requested width with
Pillow, stores it on disk, and serves the bytes afterwards with a long
``Cache-Control``. A second TV, a phone, and a full re-render all hit the local
file, not the source site.

Design constraints kept from the rest of the codebase:

* one shared ``httpx.AsyncClient`` (a client per image means a TLS handshake
  per image — that was the original 6 s/poster bug);
* downloads bounded by a semaphore so a 40-card wall cannot flood one host;
* atomic writes (``*.tmp`` → ``rename``) so an interrupted fetch never leaves a
  truncated JPEG that later looks like a cache hit;
* failures are negatively cached briefly, so a dead source is not re-fetched on
  every scroll.
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import time
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

router = APIRouter()

# A TV poster is never wider than a 4K grid cell; keeping the cap low protects
# both the cache and the box's GPU.
MAX_WIDTH = 1280
MIN_WIDTH = 64
MAX_SOURCE_BYTES = 20 * 1024 * 1024
NEGATIVE_TTL_SECONDS = 300
FETCH_ATTEMPTS = 2
IMAGE_EXTENSIONS = {".jpg"}

BROWSER_UA = (
    "Mozilla/5.0 (Linux; Android 11; SmartTV) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


class ImageProxyError(Exception):
    """Raised when a source image cannot be fetched or decoded."""


class ImageCache:
    """Disk-backed poster cache with resize-on-write."""

    def __init__(self, directory: Path, *, timeout: float = 15.0, concurrency: int = 6,
                 max_cache_bytes: int = 2 * 1024**3, default_quality: int = 78,
                 allow_private_hosts: bool = True,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.directory = Path(directory)
        self.timeout = timeout
        self.concurrency = max(1, int(concurrency))
        self.max_cache_bytes = max(0, int(max_cache_bytes))
        self.default_quality = max(30, min(95, int(default_quality)))
        self.allow_private_hosts = allow_private_hosts
        self.transport = transport
        self._client: httpx.AsyncClient | None = None
        self._semaphore: asyncio.Semaphore | None = None
        self._failures: dict[str, float] = {}
        self._hits = 0
        self._misses = 0

    # ---------------------------------------------------------------- plumbing
    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=min(8.0, self.timeout)),
                limits=httpx.Limits(max_connections=self.concurrency * 2,
                                    max_keepalive_connections=self.concurrency),
                follow_redirects=True,
                headers={"User-Agent": BROWSER_UA, "Accept": "image/*,*/*;q=0.8"},
                transport=self.transport,
            )
        return self._client

    def _limit(self) -> asyncio.Semaphore:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self.concurrency)
        return self._semaphore

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # ------------------------------------------------------------------ public
    async def get(self, url: str, width: int, quality: int | None = None) -> Path:
        """Return a local file holding ``url`` resized to ``width`` pixels wide."""
        self._validate(url, width)
        quality = self.default_quality if quality is None else max(30, min(95, int(quality)))
        key = hashlib.sha256(f"{url}|{width}|{quality}".encode("utf-8")).hexdigest()
        target = self.directory / f"{key}.jpg"
        if target.is_file() and target.stat().st_size:
            self._hits += 1
            self._touch(target)
            return target
        if self._recently_failed(url):
            raise ImageProxyError("source image failed recently")
        self._misses += 1
        try:
            content = await self._download(url)
        except Exception as exc:  # noqa: BLE001 - normalise every fetch failure
            self._failures[url] = time.time()
            raise ImageProxyError(str(exc)) from exc
        self.directory.mkdir(parents=True, exist_ok=True)
        converted = await asyncio.to_thread(self._resize, content, width, quality)
        temp = target.with_suffix(".jpg.tmp")
        try:
            temp.write_bytes(converted)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
        self._evict_if_needed()
        return target

    def cache_stats(self) -> dict:
        files = self._image_files()
        total = sum(p.stat().st_size for p in files)
        return {
            "files": len(files),
            "bytes": total,
            "max_bytes": self.max_cache_bytes,
            "usage_percent": round(total / self.max_cache_bytes * 100, 1)
            if self.max_cache_bytes else 0,
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": round(self._hits / (self._hits + self._misses) * 100, 1)
            if (self._hits + self._misses) else 0,
        }

    def cleanup(self, max_age_days: int = 60, max_bytes: int | None = None) -> dict:
        if max_age_days < 0:
            raise ValueError("max_age_days must be zero or greater")
        limit = self.max_cache_bytes if max_bytes is None else max(0, int(max_bytes))
        now = time.time()
        removed_files = removed_bytes = 0
        kept: list[tuple[Path, float, int]] = []
        for path in self._image_files():
            stat = path.stat()
            if max_age_days and now - stat.st_mtime > max_age_days * 86400:
                path.unlink(missing_ok=True)
                removed_files += 1
                removed_bytes += stat.st_size
            else:
                kept.append((path, stat.st_mtime, stat.st_size))
        current = sum(size for _, _, size in kept)
        for path, _, size in sorted(kept, key=lambda item: item[1]):
            if current <= limit:
                break
            path.unlink(missing_ok=True)
            current -= size
            removed_files += 1
            removed_bytes += size
        return {"removed_files": removed_files, "removed_bytes": removed_bytes,
                **self.cache_stats()}

    # ----------------------------------------------------------------- internals
    def _validate(self, url: str, width: int) -> None:
        if not isinstance(url, str) or not url.strip():
            raise ImageProxyError("missing source url")
        parsed = urlparse(url.strip())
        if parsed.scheme not in {"http", "https"}:
            raise ImageProxyError("only http(s) sources are allowed")
        host = (parsed.hostname or "").strip()
        if not host:
            raise ImageProxyError("source url has no host")
        lowered = host.lower()
        if lowered in {"localhost", "localhost.localdomain"}:
            raise ImageProxyError("loopback sources are not allowed")
        try:
            ip = ipaddress.ip_address(lowered.strip("[]"))
        except ValueError:
            ip = None
        if ip is not None:
            if ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise ImageProxyError("loopback/link-local/reserved sources are not allowed")
            if ip.is_private and not self.allow_private_hosts:
                raise ImageProxyError("private-network sources are disabled")
        if not MIN_WIDTH <= width <= MAX_WIDTH:
            raise ImageProxyError(f"width must be {MIN_WIDTH}..{MAX_WIDTH}")

    def _recently_failed(self, url: str) -> bool:
        stamp = self._failures.get(url)
        if not stamp:
            return False
        if time.time() - stamp > NEGATIVE_TTL_SECONDS:
            self._failures.pop(url, None)
            return False
        return True

    @staticmethod
    def _referer(url: str) -> str:
        """Same-origin referer: what a browser would send from the site itself.

        Hotlink protection typically rejects *foreign* referers but accepts the
        site's own origin (and many accept an empty one). Sending the origin is
        therefore the safest single choice.
        """
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}/"

    async def _download(self, url: str) -> bytes:
        """Fetch the source twice-wise: same-origin referer first, bare second.

        Hotlink rules are inconsistent in the wild: some sites reject a foreign
        referer but accept their own origin, others (豆瓣 style) answer 422 to
        anything carrying a referer and only serve a header-less request. Trying
        both costs one extra request only when the first is refused.
        """
        variants = ({"Referer": self._referer(url)}, {})
        async with self._limit():
            last: Exception | None = None
            for headers in variants:
                for attempt in range(FETCH_ATTEMPTS):
                    try:
                        async with self._http().stream("GET", url, headers=headers) as response:
                            response.raise_for_status()
                            ctype = response.headers.get("content-type", "").lower()
                            if not ctype.startswith("image/"):
                                raise ImageProxyError(
                                    f"source is not an image (content-type={ctype or 'unknown'})")
                            chunks: list[bytes] = []
                            size = 0
                            async for chunk in response.aiter_bytes(64 * 1024):
                                size += len(chunk)
                                if size > MAX_SOURCE_BYTES:
                                    raise ImageProxyError("source image exceeds 20 MB")
                                chunks.append(chunk)
                            return b"".join(chunks)
                    except ImageProxyError:
                        raise
                    except httpx.HTTPStatusError as exc:
                        last = exc
                        status = exc.response.status_code
                        if status in {401, 403, 422}:
                            # refused with this header set: drop the referer and retry
                            break
                        if status != 429 and status < 500:
                            raise ImageProxyError(f"source returned HTTP {status}") from exc
                        if attempt == FETCH_ATTEMPTS - 1:
                            raise ImageProxyError(f"source fetch failed: {last}") from exc
                        await asyncio.sleep(0.3)
                    except (httpx.TimeoutException, httpx.NetworkError) as exc:
                        last = exc
                        if attempt == FETCH_ATTEMPTS - 1:
                            raise ImageProxyError(f"source fetch failed: {last}") from exc
                        await asyncio.sleep(0.3)
            raise ImageProxyError(f"source fetch failed: {last}")

    def _resize(self, content: bytes, width: int, quality: int) -> bytes:
        from PIL import Image, ImageOps

        try:
            with Image.open(BytesIO(content)) as image:
                image.load()
                image = ImageOps.exif_transpose(image)
                if image.width > width:
                    height = max(1, round(image.height * width / image.width))
                    image = image.resize((width, height), Image.LANCZOS)
                if image.mode in {"RGBA", "LA", "P"}:
                    background = Image.new("RGB", image.size, (255, 255, 255))
                    rgba = image.convert("RGBA")
                    background.paste(rgba, mask=rgba.split()[-1])
                    image = background
                elif image.mode != "RGB":
                    image = image.convert("RGB")
                buffer = BytesIO()
                image.save(buffer, format="JPEG", quality=quality,
                           optimize=True, progressive=True)
                return buffer.getvalue()
        except ImageProxyError:
            raise
        except Exception as exc:  # noqa: BLE001 - any decode failure is a bad source
            raise ImageProxyError(f"source image cannot be decoded: {exc}") from exc

    def _image_files(self) -> list[Path]:
        if not self.directory.is_dir():
            return []
        return [p for p in self.directory.iterdir()
                if p.is_file() and not p.is_symlink()
                and p.suffix.lower() in IMAGE_EXTENSIONS]

    @staticmethod
    def _touch(path: Path) -> None:
        try:
            path.touch(exist_ok=True)
        except OSError:
            pass

    def _evict_if_needed(self) -> None:
        if not self.max_cache_bytes:
            return
        files = self._image_files()
        total = sum(p.stat().st_size for p in files)
        if total <= self.max_cache_bytes:
            return
        for path in sorted(files, key=lambda p: p.stat().st_mtime):
            if total <= self.max_cache_bytes:
                break
            try:
                total -= path.stat().st_size
                path.unlink(missing_ok=True)
            except OSError:
                continue


# --------------------------------------------------------------------- instance
_proxy: ImageCache | None = None


def get_proxy() -> ImageCache:
    """Build (once) the cache shared by every request in this process."""
    global _proxy
    if _proxy is None:
        from mediafusion.config import get_settings

        settings = get_settings()
        _proxy = ImageCache(
            settings.img_cache_dir,
            timeout=settings.img_fetch_timeout_seconds,
            concurrency=settings.img_fetch_concurrency,
            max_cache_bytes=settings.img_cache_max_bytes,
            default_quality=settings.img_default_quality,
            allow_private_hosts=settings.img_allow_private_hosts,
        )
    return _proxy


async def close_proxy() -> None:
    global _proxy
    if _proxy is not None:
        await _proxy.aclose()
        _proxy = None


def proxied_url(base: str, url: str | None, width: int) -> str:
    """Wrap a remote poster URL into a proxy call (used by the TVBox payload)."""
    if not url:
        return ""
    from urllib.parse import quote

    return f"{base.rstrip('/')}/api/v1/img?w={width}&u={quote(url, safe='')}"


# ------------------------------------------------------------------------ routes
def _etag(path: Path) -> str:
    stat = path.stat()
    return f'"{stat.st_size:x}-{int(stat.st_mtime):x}"'


@router.get("/img")
async def serve_image(
    u: str = Query(..., description="source poster URL (url-encoded)"),
    w: int = Query(480, ge=MIN_WIDTH, le=MAX_WIDTH, description="target width in pixels"),
    q: int | None = Query(None, ge=30, le=95, description="JPEG quality (default 78)"),
):
    """Cached, resized poster. First hit fetches the source, later hits are local."""
    from mediafusion.config import get_settings

    settings = get_settings()
    proxy = get_proxy()
    try:
        path = await proxy.get(u, w, q)
    except ImageProxyError as exc:
        raise HTTPException(404, f"image unavailable: {exc}") from exc
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={
            "Cache-Control": f"public, max-age={settings.img_client_cache_seconds}",
            "ETag": _etag(path),
            "X-Image-Cache": "disk",
        },
    )


@router.get("/img/stats")
def image_cache_stats():
    return get_proxy().cache_stats()


@router.post("/img/cleanup")
def image_cache_cleanup(max_age_days: int | None = None, max_bytes: int | None = None):
    from mediafusion.config import get_settings

    settings = get_settings()
    proxy = get_proxy()
    try:
        age = settings.img_cache_max_age_days if max_age_days is None else max_age_days
        return proxy.cleanup(max_age_days=age, max_bytes=max_bytes)
    except OSError as exc:
        raise HTTPException(500, f"image cache cleanup failed: {exc}") from exc
