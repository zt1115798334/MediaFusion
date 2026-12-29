import asyncio
import hashlib
import time
from pathlib import Path
from urllib.parse import urlparse
import httpx

TMDB_IMAGE_HOST = "image.tmdb.org"
MAX_ARTWORK_BYTES = 15 * 1024 * 1024
ARTWORK_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
DOWNLOAD_ATTEMPTS = 3

class ArtworkCache:
    def __init__(self, directory: Path, timeout: float = 20.0, max_cache_bytes: int = 2 * 1024**3):
        self.directory = Path(directory)
        self.timeout = timeout
        self.max_cache_bytes = max(0, int(max_cache_bytes))

    async def cache_tmdb_image(self, image_path: str | None, size: str) -> str | None:
        if not image_path:
            return None
        if not image_path.startswith("/") or ".." in image_path:
            raise ValueError("Invalid TMDB image path")
        url = f"https://{TMDB_IMAGE_HOST}/t/p/{size}{image_path}"
        parsed = urlparse(url)
        if parsed.hostname != TMDB_IMAGE_HOST:
            raise ValueError("Untrusted artwork host")
        suffix = Path(parsed.path).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            suffix = ".jpg"
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()
        filename = f"{key}{suffix}"
        target = self.directory / filename
        if target.is_file() and target.stat().st_size:
            return f"/artwork/{filename}"
        self.directory.mkdir(parents=True, exist_ok=True)
        response = None
        for attempt in range(DOWNLOAD_ATTEMPTS):
            try:
                async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
                    response = await client.get(url)
                    response.raise_for_status()
                break
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 429 and exc.response.status_code < 500:
                    raise
                if attempt == DOWNLOAD_ATTEMPTS - 1:
                    raise
                await asyncio.sleep(0.25 * (2 ** attempt))
            except (httpx.TimeoutException, httpx.NetworkError):
                if attempt == DOWNLOAD_ATTEMPTS - 1:
                    raise
                await asyncio.sleep(0.25 * (2 ** attempt))
        if response is None:
            raise RuntimeError("Artwork download did not return a response")
        if response.url.host != TMDB_IMAGE_HOST:
            raise ValueError("Artwork response came from an untrusted host")
        content_type = response.headers.get("content-type", "").lower()
        if not content_type.startswith("image/"):
            raise ValueError("TMDB artwork response is not an image")
        if len(response.content) > MAX_ARTWORK_BYTES:
            raise ValueError("TMDB artwork exceeds the 15 MB limit")
        temp = target.with_suffix(target.suffix + ".tmp")
        try:
            temp.write_bytes(response.content)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
        return f"/artwork/{filename}"

    def _image_files(self) -> list[Path]:
        if not self.directory.is_dir():
            return []
        return [p for p in self.directory.iterdir()
                if p.is_file() and not p.is_symlink()
                and p.suffix.lower() in ARTWORK_EXTENSIONS]

    def cache_stats(self) -> dict:
        files = self._image_files()
        total = sum(p.stat().st_size for p in files)
        return {"files": len(files), "bytes": total, "max_bytes": self.max_cache_bytes,
                "usage_percent": round(total / self.max_cache_bytes * 100, 1)
                if self.max_cache_bytes else 0}

    def cleanup(self, max_age_days: int = 180, max_bytes: int | None = None) -> dict:
        if max_age_days < 0:
            raise ValueError("max_age_days must be zero or greater")
        limit = self.max_cache_bytes if max_bytes is None else max(0, int(max_bytes))
        now = time.time()
        removed_files = removed_bytes = 0
        kept = []
        for path in self._image_files():
            stat = path.stat()
            if max_age_days and now - stat.st_mtime > max_age_days * 86400:
                path.unlink(missing_ok=True)
                removed_files += 1
                removed_bytes += stat.st_size
            else:
                kept.append((path, stat.st_mtime, stat.st_size))
        current_bytes = sum(size for _, _, size in kept)
        for path, _, size in sorted(kept, key=lambda item: item[1]):
            if current_bytes <= limit:
                break
            path.unlink(missing_ok=True)
            current_bytes -= size
            removed_files += 1
            removed_bytes += size
        return {"removed_files": removed_files, "removed_bytes": removed_bytes,
                **self.cache_stats()}
