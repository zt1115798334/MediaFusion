# Quick start

1. Copy .env.example to .env.
2. Optional: set TMDB_API_KEY to enable TMDB metadata enrichment.
3. Run docker compose up -d --build.
4. Open the poster-wall UI at http://localhost:18090 and API docs at http://localhost:18090/docs.
5. In **资源站**, add a common TVBox/MacCMS JSON API endpoint, then run collection. The adapter uses ac=list&pg=N and reads vod_id, vod_name, vod_year, vod_pic, vod_detail, and vod_play_url.
6. Open **刮削中心** and start a batch of up to 20 items. Exact unique matches are enriched automatically; ambiguous or non-exact matches enter the manual review queue. Accept or reject each candidate explicitly.

For local development: create a Python 3.11+ virtual environment, run pip install -e '.[dev]', then uvicorn mediafusion.main:app --reload.

Only catalog metadata, source playback references, and TMDB artwork are stored. Video files are never downloaded or proxied. JavaScript/JAR Spider sources are not supported.
