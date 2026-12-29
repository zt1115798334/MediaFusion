# Architecture

Adapters translate source payloads; the collector stores source-specific records; normalizers create stable title keys; deduplication only merges exact title + type + year matches. Ambiguous source records are never auto-merged.

The optional TMDB provider separates search candidates from full detail retrieval. A unique normalized exact title match is automatic only when the year also matches if known. Ambiguous or non-exact results are persisted as review candidates; the operator must accept or reject them. Batch work is bounded to 20 records per request. Failed records can be retried, while rejected records are excluded from automatic retries.

The metadata model stores original title, overview, tagline, director, cast, genres, production countries, runtime, rating and vote count. SQLite startup performs additive column upgrades for existing installations and marks interrupted enrichment jobs as failed for retry.

The FastAPI service exposes catalog/source/enrichment APIs and serves the responsive poster-wall frontend plus local artwork. TMDB artwork is fetched from the fixed image CDN host and stored under ARTWORK_DIR. The service stores metadata, source playback references, and cached TMDB images only. It never downloads, proxies, or hosts video.


## TV seasons and episodes

A matched TV record stores the season index returned by TMDB. Episode details are fetched on demand per season, then upserted locally by season number and episode number. The API exposes season summaries and episode lists; a refresh endpoint updates a selected season. This avoids eagerly requesting every episode for every series and keeps metadata retrieval bounded to the season the operator opens. Episode stills and season posters use the same fixed TMDB image CDN cache. Source-specific detail and playback URLs remain attached to the parent media record and are not rewritten.


Season refreshes upsert episodes by episode number and remove stale cached rows only when TMDB returns a non-empty episode list. An empty upstream response is treated as inconclusive and does not erase previously cached episode metadata. Season-level ratings are refreshed alongside the episode records.


## Automatic incremental collection

A single persisted scheduler configuration row controls automatic work. Scheduling is disabled on first install; the operator enables it in the enrichment center and chooses an interval (minimum 15 minutes), pages per enabled source, and an enrichment batch size (maximum 20). The FastAPI lifespan owns one cancellable polling task; it checks the persisted next-run timestamp and exits cleanly on shutdown. A process-local async lock prevents scheduled runs and manual source collection from overlapping.

Each run visits enabled sources in ID order, collects the configured number of catalog pages through the existing adapter, then enriches a bounded batch of pending/failed records when TMDB is configured. Exact-match rules remain unchanged; ambiguous matches remain in the review queue. Per-source failures are recorded without preventing other sources from running. Run status, timestamps, result counters, and the last error are persisted in SQLite. Manual one-shot execution is available independently of the schedule toggle.

The scheduler is process-local and intended for the single-container deployment. Do not scale the API to multiple worker processes/replicas without moving scheduling and locking to a dedicated worker or a distributed lock.


## Automation retry and run history

Each automation execution is persisted in `automation_runs`, including trigger type, status, start/finish timestamps, duration, counters, and error details. The API exposes the latest records at `GET /api/v1/automation/runs?limit=20` (1–100). The enrichment center displays the latest 20 runs and expandable error details. Records are retained until explicitly cleaned up; no automatic pruning is currently applied.

Source catalog fetches retry transient network errors, timeouts, HTTP 429, and HTTP 5xx responses up to three attempts with exponential delays (1s, 2s). Invalid JSON and other non-transient errors are not retried. Collection commits each successful page, so a retry safely skips already imported source IDs. A process restart marks any still-running execution as failed in SQLite instead of leaving a permanent running state.


## Source health monitoring and automatic pause

Each source stores consecutive failures, health state, last check, last successful check, response duration, and the most recent error. A successful catalog collection resets the failure streak and marks the source healthy. Failed collection marks it degraded; after five consecutive failed collection cycles it is automatically paused from scheduled and manual collection, but the source record and its existing playback links are retained.

The source management page shows the health state, last successful collection, response time, failure streak, and latest error. After repairing a source URL or upstream service, use **恢复检测** to reset its failure streak; the next collection attempt determines whether it is healthy again. This is a soft pause, not deletion or a change to the source's enabled setting.

API: `GET /api/v1/sources/health` returns health details; `POST /api/v1/sources/{id}/health/reset` clears the pause and failure streak. Existing SQLite databases are upgraded additively at startup.
