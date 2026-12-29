# MediaFusion

Standalone Python metadata catalog for TVBox-compatible VOD sources, with a responsive dark poster-wall interface. It aggregates catalog metadata and retains each site's playback reference; it does not download, proxy, or host video.

## Current milestone

- Source registry, SQLite persistence, and REST APIs.
- Common TVBox/MacCMS JSON VOD list adapter (ac=list&pg=N).
- Canonical media records with source-specific detail and playback references.
- Conservative deduplication by normalized title, media type, and exact year.
- Media detail endpoint showing linked source entries.
- Responsive poster wall with search, movie/series filters, source management, and manual collection trigger.
- Optional TMDB provider boundary, Docker Compose, and CI test workflow.

JavaScript/JAR Spider execution, automatic TMDB enrichment, artwork caching, and richer metadata review are future milestones. JavSP informed architectural research only; its source code is not copied.

See docs/QUICKSTART.md and docs/ARCHITECTURE.md.
