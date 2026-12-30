# 刮削性能：为什么慢，改了什么，实测多快

本文记录 MediaFusion 0.4.x 的 TMDB 刮削（enrichment）性能治理。所有数字都在同一台 Windows 机器
（Python 3.13、TMDB 直连、跨境链路）上实测，测量脚本见 `scripts/bench_enrich.py`，可随时复现。

## 1. 原来的瓶颈在哪里

改造前，一条记录走 `enrich_media()` 的实际开销是：

| # | 问题 | 位置 | 后果 |
|---|------|------|------|
| 1 | 每个 HTTP 请求都新建 `httpx.AsyncClient` | `providers/tmdb.py::_get`、`artwork.py::cache_tmdb_image` | 每次请求都要重新做 TCP + TLS 握手。实测单请求 1035 ms，其中约 700 ms 是握手 |
| 2 | 每条记录都新建 `TMDBClient` + `ArtworkCache` | `enrichment.py::_client_and_cache` | 连接池、任何缓存都无法跨条复用 |
| 3 | `details → poster → backdrop → 每季海报` 全串行 | `enrichment.py::_apply_metadata` | 一部 10 季的剧要排 13 次跨境往返 |
| 4 | 整批记录 `for media in pending: await enrich_media(...)` | `scheduler.py`、`api.py::bulk_enrich` | 批内完全串行，墙钟时间是所有条目之和 |
| 5 | 匹配要求「标题完全相等 + 年份完全相等」，且请求不带 `language` | `enrichment.py::choose_exact_candidate`、`tmdb.py::search` | TMDB 默认返回**英文** title，中文源名（`流浪地球`）永远匹配不上 `The Wandering Earth` → 命中率 0%，全部落到 review 分支 |
| 6 | review 分支串行下载最多 10 张候选海报 | `enrichment.py::enrich_media` | 每条未命中记录额外 10 次握手下载，这是最大的时间黑洞 |

第 5 条是「慢」的真正主因：命中率 0 意味着**每条记录都必走第 6 条最贵的分支**。

### 实测基线（改造前）

```
items                  : 8
matched / review / failed : 0 / 8 / 0        <- 全部著名影片，一条都没匹配上
wall clock             : 50.1 s  (6.27 s/条)
per item ms            : mean 6266 | median 4902 | p90 12317
throughput             : 9.6 条/分钟
```

HTTP 层面的对照实验（8 个 TMDB 搜索请求）：

| 方式 | 总耗时 | 单请求 |
|------|--------|--------|
| 每次新建 client，串行 | 8.28 s | 1035 ms |
| 共享 client，串行 | 2.47 s | 309 ms |
| 共享 client，并发 8 | 1.09 s | 136 ms（等效） |

也就是说，仅「复用连接」一项就有 3.3× 收益，「复用 + 并发」叠起来 7.6×。

## 2. 改造方案

### 2.1 连接复用与请求合并（`providers/tmdb.py`）

- `TMDBClient` 持有一个进程内共享的 `httpx.AsyncClient`，配置 `max_connections` / `max_keepalive_connections`，懒加载、`aclose()` 显式释放。
- `_get()` 用 `(path, params)` 作为 key 做**in-flight 去重**：同一批里对同一部片并发发起的相同查询只发一次网络请求，其余协程 `await` 同一个 task。
- 短 TTL 响应缓存（默认 900 s，`TMDB_CACHE_TTL_SECONDS`），上限 4096 条，避免重复查询和失败重试抖动。
- 429 / 5xx / 网络错误指数退避重试，`Retry-After` 优先（`TMDB_MAX_RETRIES`）。
- 默认带 `language=zh-CN`（`TMDB_LANGUAGE`），让 TMDB 返回**本地化片名**。

### 2.2 图片下载（`artwork.py`）

- `ArtworkCache` 同样持有共享 client，下载被 `asyncio.Semaphore(artwork_concurrency)` 限流。
- 仍然先查磁盘再下载，命中磁盘 0 请求；下载失败按原有 3 次退避重试，原子落盘（`.tmp` + `replace`）。

### 2.3 匹配规则（`enrichment.py::choose_exact_candidate`）

按可信度从高到低四段式：

1. **严格**：标题（`title` 或 `original_title`）归一化相等 + 年份完全相等 → 命中。
2. **年份容差**：`±ENRICHMENT_YEAR_TOLERANCE`（默认 1）窗口内**只有一个**候选 → 命中。
3. **票数领先**：窗口内多个候选时，只有头名票数 ≥ 50 且 ≥ 第二名 2 倍才命中，否则进人工复核。
4. **唯一标题兜底**：源站年份明显写错，但该标题在 TMDB 上**只存在一条**且票数 ≥ 20 → 命中（`ENRICHMENT_UNIQUE_TITLE_FALLBACK`，可关）。

另外 `clean_query_title()`（`normalizers.py`）会剥掉 `【高清修复版】`、`1080P`、`国语中字`、`第N季`、`S01` 这类发布标签，剥离后与原文归一化结果不同时再补一次搜索。

### 2.4 两阶段批量（`enrichment.py::enrich_batch`）

```text
第一段（并发，纯 I/O，不碰数据库）
  prepare_enrichment(ref)  ×N  ← 受 ENRICHMENT_CONCURRENCY 信号量限制
  内部：search → details → (poster, backdrop) gather → 各季海报 gather
第二段（串行，只写库）
  apply_prepared(session, media, prepared) 逐条写库并 commit
```

SQLAlchemy 的 `Session` 不是并发安全的，所以把「网络」和「写库」彻底分离：并发只发生在不碰 Session 的纯 I/O 段，写入始终由拥有该 Session 的协程串行完成。`scheduler` 与 `POST /api/v1/enrichment/bulk` 都已切到这条路径。

`_apply_metadata` 内部的两张图（海报 + 背景）和各季海报也改成 `asyncio.gather`，一部 10 季剧从 13 次串行往返变成 1 次详情 + 1 波并行图片。

### 2.5 review 分支瘦身

候选预览海报从「最多 10 张、串行」改为「`ENRICHMENT_PREVIEW_LIMIT`（默认 3）张、并行」。人工复核页本来也不需要 10 张缩略图。

## 3. 改造后实测

同一台机器、同一份 fixture（10 部电影 + 6 部剧 + 2 条噪声 + 2 条年份写错的重复条目）：

| 场景 | 条数 | 墙钟 | 吞吐 | matched |
|------|------|------|------|---------|
| 改造前，串行 | 8 | 50.1 s | 9.6 条/分 | 0 / 8 |
| 改造后，串行 `enrich_media` | 8 | 12.0 s | 40 条/分 | 8 / 8 |
| 改造后，并发 `enrich_batch` | 8 | 3.7 s | 130 条/分 | 8 / 8 |
| 改造后，并发（含剧集） | 20 | 5.9 s | 203 条/分 | 18 / 20 |
| 改造后，并发（60 条含 3 份副本） | 60 | 10.5 s | 343 条/分 | 54 / 60 |
| HTTP 接口 `POST /enrichment/bulk?limit=8` | 8 | 3.8 s | — | 7 / 8 |

- 单条耗时：6.27 s → 0.30 s（并发口径），约 **21×**
- 命中率：**0% → 90%**（剩下的 noise/`测试频道合集` 本就该进 review/failed）
- 剧集季海报全部落盘：`老友记` 11 季 / `权力的游戏` 9 季 / `纸牌屋` 7 季，含海报
- 重复条目几乎零成本：60 条里 54 条命中但只产生 70 个图片文件——in-flight 去重 + 响应缓存 + 磁盘缓存共同生效

按 343 条/分推算，4000 条新入库的刮削时间从原来的**约 7 小时**（6.3 s × 4000）降到**约 12 分钟**。

## 4. 可调项（`.env`）

| 变量 | 默认 | 说明 |
|------|------|------|
| `TMDB_LANGUAGE` | `zh-CN` | 本地化片名，中文源名能否匹配的关键；留空则回到英文 |
| `TMDB_MAX_CONNECTIONS` | 20 | 连接池上限 |
| `TMDB_MAX_RETRIES` | 3 | 429/5xx/网络错误重试次数 |
| `TMDB_CACHE_TTL_SECONDS` | 900 | 搜索结果/详情内存缓存 TTL，0 关闭 |
| `ENRICHMENT_CONCURRENCY` | 8 | 单个批次并发刮削条数 |
| `ARTWORK_CONCURRENCY` | 8 | 图片下载并发上限 |
| `ENRICHMENT_YEAR_TOLERANCE` | 1 | 年份容差（仅在严格年份无唯一命中时生效） |
| `ENRICHMENT_UNIQUE_TITLE_FALLBACK` | true | 唯一标题兜底（源站年份写错时） |
| `ENRICHMENT_PREVIEW_LIMIT` | 3 | review 候选预览海报数量 |

调参建议：跨境线路好的机器 `ENRICHMENT_CONCURRENCY` 可以上到 12~16；如果 TMDB 开始返 429，
先降低并发再降 `TMDB_MAX_RETRIES`，不要盲目堆并发。

## 5. 复现方式

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e . pytest pytest-asyncio
.venv\Scripts\python.exe scripts\bench_enrich.py --items 8                  # 串行口径
.venv\Scripts\python.exe scripts\bench_enrich.py --items 20 --mode batch    # 并发口径（含剧集）
.venv\Scripts\python.exe scripts\bench_enrich.py --items 60 --duplicates 3 --mode batch
```

脚本会建临时 SQLite + 临时 artwork 目录，跑完即删，不会污染 `data/`；`--keep` 可保留现场。
