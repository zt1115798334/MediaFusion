# TVBox 客户端接入（兼容层）

MediaFusion 现在多了一层 **TVBox / MacCMS 兼容 VOD API**。魔改后的 TVBox App 只需要在站点配置里
填一个 `api` 地址，就能拿到：海报墙分页列表、关键词搜索、分类筛选、详情页（含演职员和播放线路）。

服务端实现：`mediafusion/tvbox_api.py`，随主应用一起启动，无额外进程、无额外依赖。

## 1. 三个端点

| 端点 | 用途 |
|------|------|
| `GET /api/v1/tvbox/vod` | 兼容 CMS 的 `ac=list` / `ac=detail`，支持 `pg`、`wd`、`t`、`ids`、`limit` |
| `GET /api/v1/tvbox/classes` | 分类列表，App 用它生成筛选页签 |
| `GET /api/v1/tvbox/config` | 直接可粘贴的 TVBox `sites` 配置块，含本机 `api` 绝对地址 |

### 1.1 列表 / 搜索 / 分类

```text
/api/v1/tvbox/vod?ac=list&pg=1            # 首页，最新入库在前
/api/v1/tvbox/vod?wd=流浪地球             # 搜索，同时匹配 title 与 original_title
/api/v1/tvbox/vod?t=1&pg=2                # 分类：1 电影 / 2 剧集 / 3 全部
```

响应是标准 CMS 信封：

```json
{
  "page": 1,
  "pagecount": 3,
  "limit": 3,
  "total": 8,
  "list": [{
    "vod_id": 8,
    "vod_name": "琅琊榜",
    "vod_pic": "http://192.168.1.11:18091/artwork/c36c50...jpg",
    "vod_year": "2015",
    "type_name": "剧情",
    "vod_remarks": "TMDB 8.8",
    "vod_score": "8.8",
    "vod_lang": "",
    "vod_area": "China"
  }]
}
```

要点：

- `vod_pic` 已经是**绝对地址**（服务端按请求的 `base_url` 拼好），App 不用再处理相对路径。
- `vod_remarks` 直接可用作卡片角标：已刮削显示 `TMDB 8.8`，未刮削显示 `待刮削 / 待复核 / 未匹配`。
- `total` + `pagecount` 齐全，App 翻页逻辑按标准 CMS 处理即可，不用自己算 `offset`。

### 1.2 详情（含播放线路）

```text
/api/v1/tvbox/vod?ac=detail&ids=12
/api/v1/tvbox/vod?ac=detail&ids=12,13   # 批量，返回顺序与 ids 一致，不存在的 id 自动跳过
```

在列表字段基础上追加：

```json
{
  "vod_content": "太阳即将毁灭……",
  "vod_actor": "吴京、屈楚萧",
  "vod_director": "郭帆",
  "vod_duration": "125分钟",
  "vod_blurb": "带着地球去流浪",
  "vod_pubdate": "2026-12-30",
  "vod_play_from": "量子资源$$$非凡资源",
  "vod_play_url": "正片$https://q.com/play/8801.m3u8$$$正片$https://f.com/api.php/provide/vod?ac=detail&ids=9902"
}
```

播放字段的规则（照 TVBox 解析器要求）：

1. **一个采集源就是一条线路**，`vod_play_from` 与 `vod_play_url` 都用 `$$$` 分隔，两边**顺序严格对齐**。
2. 源条目里存了 `play_url`（采集时从源站 `vod_play_url` 抓到的 `集名$地址#集名$地址`）就原样透出，多集/多线路都能直接被播放器解析。
3. 源条目**只有详情页没有播放地址**时，自动降级为
   `正片$<source.base_url>?ac=detail&ids=<external_id>`，播放器按普通 CMS 站点回源取播放串。
4. 一个源都没采集到的片子，`vod_play_from` 与 `vod_play_url` 均为空字符串——App 应该按「暂无播放源」处理，而不是当解析失败。

### 1.3 配置块

```json
GET /api/v1/tvbox/config
{
  "sites": [
    {"key": "mediafusion", "name": "MediaFusion 海报墙", "type": 1,
     "api": "http://192.168.1.11:18091/api/v1/tvbox/vod",
     "searchable": 1, "quickSearch": 1, "filterable": 1, "ext": ""},
    {"key": "mediafusion_search", "name": "MediaFusion 搜索", "type": 3,
     "api": "http://192.168.1.11:18091/api/v1/tvbox/vod",
     "searchable": 1, "quickSearch": 1, "filterable": 0, "ext": ""}
  ],
  "walls": [{"name": "MediaFusion", "url": "http://192.168.1.11:18091/artwork"}],
  "categories": [{"type_id": 1, "type_name": "电影"}, {"type_id": 2, "type_name": "剧集"}, {"type_id": 3, "type_name": "全部"}]
}
```

`type: 1` 是内容站点，`type: 3` 是搜索聚合站点——TVBox 的「搜索」页要求后者存在，所以给两条。

## 2. 字段映射表

| TVBox 字段 | MediaFusion 来源 |
|---|---|
| `vod_id` | `media.id` |
| `vod_name` | `media.title` |
| `vod_pic` | `media.poster_path`（缺则 `backdrop_path`），拼成绝对 URL |
| `vod_year` | `media.year` |
| `type_name` | `media.genres`（JSON 数组转「、」），缺则用 `media_type` 中文名 |
| `vod_remarks` | `TMDB {vote_average}` 或刮削状态 |
| `vod_score` | `media.vote_average` |
| `vod_area` | `media.production_countries` |
| `vod_content` | `media.overview` |
| `vod_actor` | `media.cast`（最多 6 位） |
| `vod_director` | `media.director` |
| `vod_blurb` | `media.tagline` |
| `vod_duration` | `media.runtime` |
| `vod_pubdate` | `media.enriched_at` |
| `vod_play_from` | `source_items.source.name` |
| `vod_play_url` | `source_items.play_url`，缺失则回源 `ac=detail&ids=` |

## 3. App 侧要做的三件事

1. **站点类型**：把 MediaFusion 当成一个普通 `type: 1` 的 CMS 站点，`api` 填 `/api/v1/tvbox/vod`，`searchable=1`、`quickSearch=1`。
2. **播放**：详情响应里的 `vod_play_url` 直接交给现有播放器解析（`$$$` 分线路、`#` 分集、`$` 分集名与地址），**不需要**改播放器逻辑。
3. **分类页**：用 `/tvbox/classes` 的 `type_id` 作为 `t` 参数；想加「最近更新」就固定 `t=3`。

## 4. 已知限制（魔改时留个心眼）

- **中文片名才能搜到的场景**：`wd` 同时匹配 `title` 和 `original_title`，所以中文名、英文原名都能命中；但拼音、别名不在库里。
- **年份/评分缺失**：未刮削的条目 `vod_score` 为空、`type_name` 退化为「电影/剧集」，属预期。
- **无每集 URL**：季/集表（`/media/{id}/seasons/...`）只有 TMDB 分集元数据，播放地址只存在于 `vod_play_url` 的整串里，靠 `#` 序号对齐。
- **`vod_area` 是英文国名**（TMDB 返回 `China`、`United States`），要中文需在 `tvbox_api.py::_vod_row` 里加一张映射表。
- **明文 HTTP**：Android 9+ 需要在 App 侧 `usesCleartextTraffic="true"`，否则 `http://` 直接被拒。
- **CORS**：主应用已挂 `CORSMiddleware(allow_origins=["*"])`，方便 WebView / 浏览器调试；原生请求不受影响。

## 5. 验收命令

```powershell
# 起服务（18090 若被占用就换端口）
.venv\Scripts\python.exe -m uvicorn mediafusion.main:app --host 0.0.0.0 --port 18091

# 接口自检
curl "http://127.0.0.1:18091/api/v1/tvbox/vod?ac=list&pg=1&limit=3"
curl "http://127.0.0.1:18091/api/v1/tvbox/vod?wd=流浪地球"
curl "http://127.0.0.1:18091/api/v1/tvbox/vod?ac=detail&ids=6"
curl "http://127.0.0.1:18091/api/v1/tvbox/config"
```

自动化测试见 `tests/test_tvbox_api.py`（信封、翻页、搜索、分类、线路拼装与回源降级、批量顺序）。
