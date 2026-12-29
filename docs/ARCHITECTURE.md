# Architecture

Adapters translate source payloads; the collector stores source-specific records; normalizers create stable title keys; deduplication only merges exact title + type + year matches. Ambiguous source records are never auto-merged.

The optional TMDB provider separates search candidates from full detail retrieval. A unique normalized exact title match is automatic only when the year also matches if known. Ambiguous or non-exact results are persisted as review candidates; the operator must accept or reject them. Batch work is bounded to 20 records per request. Failed records can be retried, while rejected records are excluded from automatic retries.

The metadata model stores original title, overview, tagline, director, cast, genres, production countries, runtime, rating and vote count. SQLite startup performs additive column upgrades for existing installations and marks interrupted enrichment jobs as failed for retry.

The FastAPI service exposes catalog/source/enrichment APIs and serves the responsive poster-wall frontend plus local artwork. TMDB artwork is fetched from the fixed image CDN host and stored under ARTWORK_DIR. The service stores metadata, source playback references, and cached TMDB images only. It never downloads, proxies, or hosts video.


## TV seasons and episodes

A matched TV record stores the season index returned by TMDB. Episode details are fetched on demand per season, then upserted locally by season number and episode number. The API exposes season summaries and episode lists; a refresh endpoint updates a selected season. This avoids eagerly requesting every episode for every series and keeps metadata retrieval bounded to the season the operator opens. Episode stills and season posters use the same fixed TMDB image CDN cache. Source-specific detail and playback URLs remain attached to the parent media record and are not rewritten.


Season refreshes upsert episodes by episode number and remove stale cached rows only when TMDB returns a non-empty episode list. An empty upstream response is treated as inconclusive and does not erase previously cached episode metadata. Season-level ratings are refreshed alongside the episode records.
