# MediaFusion

Standalone Python metadata catalog for TVBox-compatible VOD sources, with a responsive dark poster-wall interface. It aggregates catalog metadata and retains each site's playback reference; it does not download, proxy, or host video.

## Current milestone

- Source registry, SQLite persistence, and REST APIs.
- Common TVBox/MacCMS JSON VOD list adapter (ac=list&pg=N).
- Canonical media records with source-specific detail and playback references.
- Conservative deduplication by normalized title, media type, and exact year.
- Responsive poster wall, search, movie/series filters, source management, and manual collection.
- TMDB detail enrichment: original title, overview, tagline, director, cast, genres, countries, runtime, rating, and vote count.
- Bounded batch enrichment, manual candidate review/accept/reject, and retry of failed records.
- Local poster/backdrop caching from TMDB's image CDN, with usage statistics, age/size-based cleanup, and transient download retries.
- Additive SQLite schema upgrade for existing media databases.
- Docker Compose deployment and automated tests.

## Setup

Copy .env.example to .env. Set TMDB_API_KEY to enable metadata enrichment. Run `docker compose up -d --build`, then open http://localhost:18090. API documentation is at /docs.

See docs/QUICKSTART.md, docs/ARCHITECTURE.md, and docs/TMDB_AND_ARTWORK.md.

JavaScript/JAR Spider execution remains future work. JavSP informed architectural research only; its source code is not copied.


## Automatic collection

Open **刮削中心 → 自动增量采集** to enable scheduled catalog collection. Scheduling is off by default. Choose an interval and the number of catalog pages to fetch from each enabled source; each run then attempts to enrich up to 20 pending records when `TMDB_API_KEY` is configured. Manual one-shot execution remains available. Scheduler settings and the last-run summary are stored in SQLite and survive restarts. The built-in scheduler assumes one API process/container; do not run multiple Uvicorn workers for this single-process scheduler.
