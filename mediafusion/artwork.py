import hashlib
from pathlib import Path
from urllib.parse import urlparse
import httpx

TMDB_IMAGE_HOST = "image.tmdb.org"
MAX_ARTWORK_BYTES = 15 * 1024 * 1024

class ArtworkCache:
    def __init__(self, directory: Path, timeout: float = 20.0):
        self.directory = Path(directory)
        self.timeout = timeout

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
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
            response = await client.get(url)
            response.raise_for_status()
        if response.url.host != TMDB_IMAGE_HOST:
            raise ValueError("Artwork response came from an untrusted host")
        content_type = response.headers.get("content-type", "").lower()
        if not content_type.startswith("image/"):
            raise ValueError("TMDB artwork response is not an image")
        if len(response.content) > MAX_ARTWORK_BYTES:
            raise ValueError("TMDB artwork exceeds the 15 MB limit")
        temp = target.with_suffix(target.suffix + ".tmp")
        temp.write_bytes(response.content)
        temp.replace(target)
        return f"/artwork/{filename}"
