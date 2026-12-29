# MediaFusion

Standalone Python metadata catalog for TVBox-compatible VOD sources. It collects catalog metadata and keeps each site's playback reference; it does not download, proxy, or host video.

## First milestone

- Source registry API and SQLite persistence.
- Common TVBox/MacCMS JSON VOD list adapter (ac=list&pg=N).
- Canonical media records with source-specific item/playback references.
- Conservative deduplication by normalized title, media type, and exact year; ambiguous or missing-year matches are not silently merged.
- Optional TMDB search provider boundary.
- Docker Compose deployment and automated tests/CI.

JavaScript/JAR Spider execution, automatic TMDB enrichment, artwork download/cache, and a poster-wall UI are later milestones. JavSP informed architectural research only; its source code is not copied.

See docs/QUICKSTART.md and docs/ARCHITECTURE.md.
