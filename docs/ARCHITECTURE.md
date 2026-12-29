# Architecture

Adapters translate site payloads; collector stores source-specific records; normalizer creates stable title keys; deduplication only merges exact title + type + year matches. Ambiguous records are never auto-merged. TMDB is an optional provider boundary. The service stores metadata and playback references only; it never downloads, proxies, or hosts video.
