# MediaFusion

Standalone Python metadata catalog for TVBox-compatible VOD sources, with a responsive dark poster-wall interface. It aggregates catalog metadata and retains each site's playback reference; it does not download, proxy, or host video.

## Current milestone

- Source registry, SQLite persistence, and REST APIs.
- Common TVBox/MacCMS JSON VOD list adapter (ac=list&pg=N).
- TVBox configuration discovery: parse and persist site metadata, import/reuse compatible CMS JSON endpoints, then immediately collect selected catalogs (up to 100 pages per source, stopping at an empty page), deduplicate records, and start a TMDB enrichment batch. Saved configs can optionally synchronize on an independent schedule, discovering new and removed CMS sites without deleting historical catalog records.
- Canonical media records with source-specific detail and playback references.
- Conservative deduplication by normalized title, media type, and exact year.
- Responsive poster wall, search, movie/series filters, source management, and manual collection.
- TMDB detail enrichment: original title, overview, tagline, director, cast, genres, countries, runtime, rating, and vote count.
- Bounded batch enrichment, manual candidate review/accept/reject, and retry of failed records.
- Concurrent scraping: one shared keep-alive HTTP pool per process, in-flight request de-duplication, short-TTL response cache, `zh-CN` localized titles with title/original-title matching plus year tolerance, and a two-phase batch runner (network phase concurrent, database phase serialized). Measured 6.3 s → 0.3 s per item and 0% → 90% match rate; see [刮削性能](docs/SCRAPING_PERFORMANCE.md).
- Local poster/backdrop caching from TMDB's image CDN, with usage statistics, age/size-based cleanup, and transient download retries.
- Additive SQLite schema upgrade for existing media databases.
- TVBox/MacCMS compatible VOD API (`/api/v1/tvbox/vod`) so a TVBox client only needs one `api` URL for the poster wall, search, category filter and detail page; see [TVBox 客户端接入](docs/TVBOX_CLIENT.md).
- Docker Compose deployment and automated tests.
- Scheduled incremental collection, run history, source health monitoring, and automatic pause after five consecutive failed collection cycles.

## Documentation

- **[完整使用说明](docs/USER_GUIDE.md)** — deployment, source setup, collection, TMDB scraping, scheduled tasks, source health, cache, backup/restore, and troubleshooting.
- [Quick start](docs/QUICKSTART.md)
- [页面设计规范](docs/DESIGN_SYSTEM.md) — 视觉方向、颜色、排版、间距与交互规范（参考 unslop 并保留 CC BY 4.0 致谢）\n- [Architecture](docs/ARCHITECTURE.md)
- [TMDB metadata and artwork cache](docs/TMDB_AND_ARTWORK.md)
- [刮削性能：瓶颈、改造与实测](docs/SCRAPING_PERFORMANCE.md)
- [TVBox 客户端接入（兼容层）](docs/TVBOX_CLIENT.md)

## 部署（Ubuntu 24.04 / 腾讯云 CVM）

线上实例：`http://101.43.2.135:18091`（本机 18090 已被其它容器占用，故用 18091；端口以腾讯云**安全组入站规则**为准，必须放行）。

```bash
# 1) 依赖：Ubuntu 默认没有 ensurepip，venv 要先装
sudo apt-get update && sudo apt-get install -y python3.12-venv

# 2) 上传并解包（tar 排除 __pycache__）
mkdir -p ~/mediafusion && tar -xzf mediafusion.tar.gz -C ~/mediafusion && cd ~/mediafusion

# 3) 虚拟环境 + 安装
python3 -m venv .venv && .venv/bin/pip install -q --upgrade pip setuptools wheel && .venv/bin/pip install -q .

# 4) systemd 托管
sudo tee /etc/systemd/system/mediafusion.service >/dev/null <<'UNIT'
[Unit]
Description=MediaFusion (TVBox metadata + poster cache proxy)
After=network.target
[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/mediafusion
EnvironmentFile=/home/ubuntu/mediafusion/.env
ExecStart=/home/ubuntu/mediafusion/.venv/bin/uvicorn mediafusion.main:app --host 0.0.0.0 --port 18091 --workers 1
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload && sudo systemctl enable --now mediafusion
curl -sS http://127.0.0.1:18091/health   # {"status":"ok","service":"mediafusion"}
```

境内服务器注意两点：

- **`TMDB_BASE_URL` 改成 `https://api.tmdb.org/3`**。`api.themoviedb.org` 在国内直连超时（TCP 握手就被掐），`api.tmdb.org` 同一套 API 可用；`image.tmdb.org` 本身可直连，海报不用额外代理。
- 公网机把 `IMG_ALLOW_PRIVATE_HOSTS=false`，避免图片代理被用来探测内网地址。

## Quick start

Copy `.env.example` to `.env`, optionally set `TMDB_API_KEY`, then run:

```bash
docker compose up -d --build
```

Open `http://localhost:18090`; API documentation is at `http://localhost:18090/docs`.

The built-in scheduler is disabled by default and assumes a single API process/container. See the full user guide before enabling automatic collection.

JavaScript/JAR Spider execution remains future work. JavSP informed architectural research only; its source code is not copied.
