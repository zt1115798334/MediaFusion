# Architecture

Adapters translate source payloads; the collector stores source-specific records; normalizers create stable title keys; deduplication only merges exact title + type + year matches. Ambiguous source records are never auto-merged.

The optional TMDB provider separates search candidates from full detail retrieval. A unique normalized exact title match is automatic only when the year also matches if known. Ambiguous or non-exact results are persisted as review candidates; the operator must accept or reject them. Batch work is bounded to 20 records per request. Failed records can be retried, while rejected records are excluded from automatic retries.

The metadata model stores original title, overview, tagline, director, cast, genres, production countries, runtime, rating and vote count. SQLite startup performs additive column upgrades for existing installations and marks interrupted enrichment jobs as failed for retry.

The FastAPI service exposes catalog/source/enrichment APIs and serves the responsive poster-wall frontend plus local artwork. TMDB artwork is fetched from the fixed image CDN host and stored under ARTWORK_DIR. The service stores metadata, source playback references, and cached TMDB images only. It never downloads, proxies, or hosts video.
