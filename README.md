# MediaFusion

A standalone Python service that aggregates TVBox-compatible VOD catalogs, normalizes and deduplicates media records, enriches metadata through pluggable providers, caches artwork, and exposes a REST API for future TV clients.

> MediaFusion stores metadata and source playback references only. It does not download or host video files.

## Project status

Initial project foundation is being built. The first supported source type is the standard TVBox JSON VOD API. JavaScript/JAR Spider support is intentionally left behind a future adapter boundary.

## Principles

- Independent implementation; JavSP is used as architectural research, not copied code.
- Provider/adapter-based design for sources and metadata.
- Conservative deduplication: uncertain matches are not silently merged.
- Respect source terms, rate limits, robots/access restrictions, and metadata-provider licenses.
- No video downloading, proxying, or hosting.

## Quick start

See `docs/QUICKSTART.md` after the first development milestone.