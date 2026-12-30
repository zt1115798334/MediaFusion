# MediaFusion

Standalone Python metadata catalog for TVBox-compatible VOD sources, with a responsive dark poster-wall interface. It aggregates catalog metadata and retains each site's playback reference; it does not download, proxy, or host video.

## Current milestone

- Source registry, SQLite persistence, and REST APIs.
- Common TVBox/MacCMS JSON VOD list adapter (ac=list&pg=N).
- TVBox configuration discovery: parse and persist site metadata, import/reuse compatible CMS JSON endpoints, then immediately collect selected catalogs (up to 100 pages per source, stopping at an empty page), deduplicate records, and start a TMDB enrichment batch. Saved configs can optionally synchronize on an independent schedule, discovering new and removed CMS sites without deleting historical catalog records.
- Canonical media records with source-specific detail and playback references.
- Conservative deduplication by normalized title, media type, and exact year.
- Responsive poster wall, search, movie/series filters, source management, and manual collection.
- TMDB detail enrichment: original title, overview, tagline, director, cast, genres, countries, runtime, rating, and vote count.
- Bounded batch enrichment, manual candidate review/accept/reject, and retry of failed records.
- Concurrent scraping: one shared keep-alive HTTP pool per process, in-flight request de-duplication, short-TTL response cache, `zh-CN` localized titles with title/original-title matching plus year tolerance, and a two-phase batch runner (network phase concurrent, database phase serialized). Measured 6.3 s → 0.3 s per item and 0% → 90% match rate; see [刮削性能](docs/SCRAPING_PERFORMANCE.md).
- Local poster/backdrop caching from TMDB's image CDN, with usage statistics, age/size-based cleanup, and transient download retries.
- Additive SQLite schema upgrade for existing media databases.
- TVBox/MacCMS compatible VOD API (`/api/v1/tvbox/vod`) so a TVBox client only needs one `api` URL for the poster wall, search, category filter and detail page; see [TVBox 客户端接入](docs/TVBOX_CLIENT.md).
- Docker Compose deployment and automated tests.
- Scheduled incremental collection, run history, source health monitoring, and automatic pause after five consecutive failed collection cycles.

## Documentation

- **[完整使用说明](docs/USER_GUIDE.md)** — deployment, source setup, collection, TMDB scraping, scheduled tasks, source health, cache, backup/restore, and troubleshooting.
- [Quick start](docs/QUICKSTART.md)
- [页面设计规范](docs/DESIGN_SYSTEM.md) — 视觉方向、颜色、排版、间距与交互规范（参考 unslop 并保留 CC BY 4.0 致谢）\n- [Architecture](docs/ARCHITECTURE.md)
- [TMDB metadata and artwork cache](docs/TMDB_AND_ARTWORK.md)
- [刮削性能：瓶颈、改造与实测](docs/SCRAPING_PERFORMANCE.md)
- [TVBox 客户端接入（兼容层）](docs/TVBOX_CLIENT.md)

## Quick start

Copy `.env.example` to `.env`, optionally set `TMDB_API_KEY`, then run:

```bash
docker compose up -d --build
```

Open `http://localhost:18090`; API documentation is at `http://localhost:18090/docs`.

The built-in scheduler is disabled by default and assumes a single API process/container. See the full user guide before enabling automatic collection.

JavaScript/JAR Spider execution remains future work. JavSP informed architectural research only; its source code is not copied.
