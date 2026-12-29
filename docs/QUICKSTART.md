# Quick start

For a complete, step-by-step operator manual—including deployment, source configuration, collection, TMDB enrichment, scheduled jobs, source health, cache management, backup/restore, and troubleshooting—see [User Guide](USER_GUIDE.md).

1. Copy `.env.example` to `.env`.
2. Optional: set `TMDB_API_KEY` to enable TMDB metadata enrichment.
3. Run `docker compose up -d --build`.
4. Open the poster-wall UI at `http://localhost:18090` and API documentation at `http://localhost:18090/docs`.
5. In **资源站**, add a common TVBox/MacCMS JSON API endpoint, then run collection. The adapter uses `ac=list&pg=N` and reads `vod_id`, `vod_name`, `vod_year`, `vod_pic`, `vod_detail`, and `vod_play_url`.
6. Open **刮削中心** and start a batch of up to 20 items. Exact unique matches are enriched automatically; ambiguous or non-exact matches enter the manual review queue. Accept or reject each candidate explicitly.

For local development: create a Python 3.11+ virtual environment, run `pip install -e ".[dev]"`, then `uvicorn mediafusion.main:app --reload`.

Only catalog metadata, source playback references, and TMDB artwork are stored. Video files are never downloaded or proxied. JavaScript/JAR Spider sources are not supported.

## Automatic collection

Open **刮削中心 → 自动增量采集** to enable scheduled catalog collection. Scheduling is off by default. Choose an interval and the number of catalog pages to fetch from each enabled source; each run then attempts to enrich up to 20 pending records when `TMDB_API_KEY` is configured. Manual one-shot execution remains available. Scheduler settings and the last-run summary are stored in SQLite and survive restarts. The built-in scheduler assumes one API process/container; do not run multiple Uvicorn workers for this single-process scheduler.

## Source health

Each source is monitored after collection. Five consecutive failed collection cycles pause further collection for that source. Repair the upstream API and use **恢复检测** on the source card before trying again. This soft pause preserves the source and its stored playback references.
