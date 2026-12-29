# TMDB metadata and artwork

Set TMDB_API_KEY in .env, then restart the service. Open a media detail and choose **TMDB 刮削**. The service searches the matching movie/TV endpoint and only accepts a unique exact normalized title match; when the local year is known, the TMDB year must also match. Ambiguous or missing matches leave the record untouched.

Poster and backdrop images are fetched only from TMDB's image CDN, validated as image responses, limited to 15 MB, and stored under ARTWORK_DIR. The API returns local /artwork/... paths. No video data is downloaded or proxied.

Endpoint: POST /api/v1/media/{media_id}/enrich. Missing API key returns 503; no exact match returns matched=false. Existing TMDB IDs are not overwritten.
