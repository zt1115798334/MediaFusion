# TMDB metadata, bulk enrichment, and artwork

Set TMDB_API_KEY in .env and restart the service. A media detail can be enriched individually; the **刮削中心** also supports bounded batches (20 by default, maximum 50 per request).

Automatic matching remains conservative: a unique normalized exact title is required, and the year must match when the local year is known. Non-exact or ambiguous search results are stored as review candidates and do not modify the media record. Choose the correct candidate in the review queue to confirm it.

Accepted metadata includes original title, overview, tagline, director, up to 12 cast names, genres, production countries, runtime, TMDB rating and vote count. Poster and backdrop images are fetched only from TMDB's fixed image CDN host and cached locally. The app never downloads or proxies video.

Database startup adds the new metadata columns to existing SQLite databases with additive ALTER TABLE statements; existing media/source rows are retained.

Endpoints:
- POST /api/v1/media/{media_id}/enrich
- POST /api/v1/enrichment/bulk?limit=20
- GET /api/v1/enrichment/review
- POST /api/v1/enrichment/candidates/{candidate_id}/accept
