# Architecture

Adapters translate site payloads; collector stores source-specific records; normalizer creates stable title keys; deduplication only merges exact title + type + year matches. Ambiguous records are never auto-merged. The optional TMDB provider searches the appropriate movie/TV catalog; enrichment accepts only a unique exact normalized title match and, when known, an exact year. Artwork is fetched from TMDB's fixed image CDN host and stored under ARTWORK_DIR.

The FastAPI service exposes catalog/source/enrichment APIs and serves the responsive poster-wall frontend plus local artwork. The service stores metadata, source playback references, and cached TMDB images only. It never downloads, proxies, or hosts video.
