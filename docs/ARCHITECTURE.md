# Architecture

Adapters translate site payloads; collector stores source-specific records; normalizer creates stable title keys; deduplication only merges exact title + type + year matches. Ambiguous records are never auto-merged. TMDB is an optional provider boundary. The FastAPI service exposes catalog/source APIs and serves a lightweight responsive poster-wall frontend.

The service stores metadata and playback references only. It never downloads, proxies, or hosts video. The initial frontend opens a source detail page or playback URL supplied by the catalog; it does not embed a player.
