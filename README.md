# MediaFusion

Standalone Python metadata catalog for TVBox-compatible VOD sources, with a responsive dark poster-wall interface. It aggregates catalog metadata and retains each site's playback reference; it does not download, proxy, or host video.

## Current milestone

- Source registry, SQLite persistence, and REST APIs.
- Common TVBox/MacCMS JSON VOD list adapter (ac=list&pg=N).
- Canonical media records with source-specific detail and playback references.
- Conservative deduplication by normalized title, media type, and exact year.
- Responsive poster wall with search, movie/series filters, source management, and manual collection.
- Optional TMDB matching with exact normalized title and year safeguards.
- Local poster/backdrop caching from TMDB's image CDN.
- Docker Compose deployment and automated tests.

## Setup

Copy .env.example to .env. Set TMDB_API_KEY to enable manual metadata enrichment. Run `docker compose up -d --build`, then open http://localhost:18090. API documentation is at /docs.

See docs/QUICKSTART.md, docs/ARCHITECTURE.md, and docs/TMDB_AND_ARTWORK.md.

JavaScript/JAR Spider execution, automated bulk enrichment, and richer metadata review remain future work. JavSP informed architectural research only; its source code is not copied.
