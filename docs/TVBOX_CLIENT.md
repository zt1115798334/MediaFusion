# TVBox 客户端接入（兼容层）

MediaFusion 有一层 **TVBox / MacCMS 兼容 VOD API**（`mediafusion/tvbox_api.py`），客户端只要在站点配置里
填一个 `api` 地址，就能拿到海报墙分页、分类页、搜索、详情（含演职员与播放线路）。

本文件里所有请求/响应契约都按 `CatVodTVOfficial-TVBoxOSC`（`com.github.tvbox.osc`）的
`SourceViewModel` / `ApiConfig` / `AbsJson` / `AbsSortJson` 实际行为对齐，不是照抄通用 CMS 文档。

## 1. 客户端实际会发这四种请求

这是最容易踩坑的地方：**这个客户端对分类页和搜索也发 `ac=detail`**，只有带 `ids` 才是真详情。

| 场景 | 客户端发起的请求 | 服务端行为 |
|---|---|---|
| 首页/分类页签 | `GET <api>`（**无任何参数**） | 返回 `{"class":[...], "list":[已刮削的最新条目]}` |
| 分类翻页 | `GET <api>?ac=detail&t=<type_id>&pg=<页码>` | 按 `t` 过滤后分页返回信封 |
| 搜索 | `GET <api>?wd=<关键词>&ac=detail` | 同时匹配 `title` 与 `original_title` |
| 详情 | `GET <api>?ac=detail&ids=<id[,id]>` | 返回详情 + `vod_play_from/vod_play_url` |
| 「我的」页签 | `GET <api>?t=my0` | 返回空列表（收藏由客户端本地 Room 库负责） |

所以服务端的判定顺序是：**有 `ids` → 详情；否则一律按列表处理**。

## 2. 响应契约

### 2.1 信封（`AbsJson` 解析）

```json
{
  "code": 1,
  "msg": "数据列表",
  "page": 1,
  "pagecount": 3,
  "limit": "2",
  "total": 5,
  "class": [{"type_id":"1","type_name":"电影"},{"type_id":"2","type_name":"剧集"},{"type_id":"3","type_name":"全部"}],
  "list": [ ... ]
}
```

- `limit` 是**字符串**：客户端用 `Integer.parseInt(limit)` 取 `pagesize`，`total` 是 `recordcount`。
- `class` 出现在**每个**列表响应里；首页那次无参数请求就靠它生成分类页签（`AbsSortJson.toAbsSortXml` 里 `classes` 为 null 会 NPE）。
- `type_id` 也是字符串，客户端存成 `SortData.id` 再原样回填 `t`。

### 2.2 列表项（轻量，不带播放字段）

```json
{
  "vod_id": 7,
  "vod_name": "无双",
  "vod_pic": "http://192.168.1.11:18091/artwork/98db6b0c....jpg",
  "vod_year": "2018",
  "type_name": "动作、犯罪、悬疑",
  "vod_remarks": "TMDB 7.1",
  "vod_score": "7.1",
  "vod_lang": "",
  "vod_area": "China、Hong Kong SAR China"
}
```

`vod_pic` 已按请求 `base_url` 拼成**绝对地址**；`vod_remarks` 直接当卡片角标
（已刮削 `TMDB 7.1`，未刮削 `待刮削/待复核/未匹配`）；`vod_year` 为空时客户端会 try/catch 成 0，不会崩。

### 2.3 详情（多出正文与播放线）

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

播放字段规则（`AbsJsonVod.toXmlVideo()` 就是按这个解析的）：

1. **一个采集源 = 一条线路**，两个字段都用 `$$$` 分隔且**顺序严格一对一对齐**；
2. 源条目里有 `play_url`（采集时抓到的 `集名$地址#集名$地址`）→ 原样透出，多集多线路播放器可直接解析；
3. 源条目只有详情页 → 自动降级成 `正片$<source.base_url>?ac=detail&ids=<external_id>`；
4. 一条源都没采集到 → 两个字段都是空串，客户端应显示「暂无播放源」，不要当解析失败。

### 2.4 首页那次请求会带播放字段

首页无参数请求返回的 `list` 是「已刮削 + 最新」的 20 条，并且**带 `vod_play_from/vod_play_url`**，
这样首页推荐的海报点开就能直接播；分类页与搜索页的列表则刻意保持轻量，播放字段留给详情请求。

## 3. 站点配置

`GET /api/v1/tvbox/config` 直接输出可粘贴的配置：

```json
{
  "sites": [{"key":"mediafusion","name":"MediaFusion 海报墙","type":1,
             "api":"http://192.168.1.11:18091/api/v1/tvbox/vod",
             "searchable":1,"quickSearch":1,"filterable":0,"ext":""}],
  "lives": [], "pars": [], "flags": [], "rules": [],
  "categories": [{"type_id":"1","type_name":"电影"},{"type_id":"2","type_name":"剧集"},{"type_id":"3","type_name":"全部"}]
}
```

只给 `type: 1`：这个客户端把 `type: 3` 当 **jar spider**（`ApiConfig.getCSP` 会去加载 .jar），
CMS HTTP 地址填 `type: 3` 会直接走 `Spider` 分支然后失败。搜索能力由 `searchable/quickSearch` 提供。

## 4. 魔改 App 时改哪些文件（TVBoxOSC）

| 你想改的效果 | 落点 |
|---|---|
| 请求参数 / 加 `pg`、`limit`、自定义筛选 | `app/src/main/java/com/github/tvbox/osc/viewmodel/SourceViewModel.java`（`getSort` 无参请求、`getList` 发 `ac=detail&t&pg`、`getSearch` 发 `wd`+`ac=detail`、`getDetail` 发 `ac=detail&ids`） |
| 配置解析（新字段、`categories`、代理、`clan://`） | `.../api/ApiConfig.java`（`parseJson` 第 225 行起） |
| 响应字段扩展（新 `vod_*` 字段） | `.../bean/AbsJson.java`（`AbsJsonVod` 与 `toXmlVideo`）、`.../bean/AbsSortJson.java`（`class`/`list`） |
| 分类页签排序与过滤 | `.../util/DefaultConfig.java`（`adjustSort`，注意它会给列表头插一个 `my0`「我的」） |
| 播放器内核/解析规则 | `.../player/`、`.../util/PlayerHelper.java`、`player/` 模块（ExoPlayer 2.14.2） |

默认 `applicationId` 是 `com.github.tvbox.osc`，改包名记得同步 `AndroidManifest.xml` 的 `package` 与 `provider` authorities。

## 5. 已知限制

- **`vod_area` 是英文国名**（TMDB 返回 `China`），要中文得在 `tvbox_api.py::_vod_row` 加映射表。
- **没有每集 URL 层**：季/集接口只给 TMDB 分集元数据，播放地址只在 `vod_play_url` 整串里按 `#` 序号对齐。
- **未刮削条目不进首页**：首页只列 `enrichment_status=matched`，避免首页全是灰卡；分类页仍包含全部。
- **拼音/别名搜不到**：`wd` 只匹配 `title` 与 `original_title`。
- **明文 HTTP**：该客户端 `AndroidManifest.xml` 已设 `android:usesCleartextTraffic="true"`，`http://` 可直接用。
- **CORS**：主应用已挂 `CORSMiddleware(allow_origins=["*"])`，WebView/浏览器调试不受影响。

## 6. 验收

```powershell
.venv\Scripts\python.exe -m uvicorn mediafusion.main:app --host 0.0.0.0 --port 18091
curl "http://127.0.0.1:18091/api/v1/tvbox/vod"                            # 首页：class + 已刮削列表
curl "http://127.0.0.1:18091/api/v1/tvbox/vod?ac=detail&t=1&pg=1"          # 分类页
curl "http://127.0.0.1:18091/api/v1/tvbox/vod?wd=流浪&ac=detail"           # 搜索
curl "http://127.0.0.1:18091/api/v1/tvbox/vod?ac=detail&ids=1"             # 详情
curl "http://127.0.0.1:18091/api/v1/tvbox/config"                          # 站点配置
```

自动化测试：`tests/test_tvbox_api.py`，覆盖上面四种请求形态、`my0`、信封 `limit` 字符串、
线路拼装与回源降级、批量详情顺序。

## 7. 两个候选客户端底座对比（2026-12 实测源码）

| 维度 | `CatVodTVOfficial-TVBoxOSC` | `kukuqi666/TVboxOSC` |
| --- | --- | --- |
| 工程 | rootProject `TVBox`，`com.github.tvbox.osc` | rootProject `TVBoxMobile`，`com.kukuqi.tvbox.osc`，v3.1.2 |
| 语言/构建 | 纯 Java 28.6k 行，Java 8 + AGP 4.2.1，compileSdk 30 | Java 96k 行 + Kotlin 2.2.20，AGP 9.3.1，compileSdk 37 |
| 兼容性 | minSdk 16，`armeabi-v7a`（老盒子友好） | minSdk 24，**仅 arm64-v8a** |
| CMS 访问 | `viewmodel/SourceViewModel` 直接拼 `ac=` | 收敛到 `engine/core` 的 `SiteApi` + `api/loader/{Jar,Js,Py,Node,Spider}` |
| 首页请求 | 无参数 `GET api` | 无参数 `GET api`（`type 1` 同构） |
| 分类/搜索/详情 | `ac=detail&t&pg` / `wd&ac=detail` / `ac=detail&ids` | 同构，另发 `quick`、`extend`，`pg` 也带在搜索；type1 有筛选时加 `f` |
| 额外行为 | 无 | `fetchPic`：首页条目缺 `vod_pic` 时批量补一次 `ac=detail&ids=...` |
| 许可证 | AGPL-3.0 | AGPL-3.0 |

结论：两者对本兼容层**都能直接吃**（本层已按同构契约实现，`fetchPic` 因列表永远带图不会触发）。
选型建议：

- 想**改得动、编译快、兼容老 32 位盒子** → 用 `CatVodTVOfficial-TVBoxOSC`，改动面小，只需在
  `SourceViewModel` 里换默认配置地址。
- 想要**现代工程 + 播放器/运行时齐全**（MPV、QuickJS、Python、Node、DRM、弹幕、字幕）→ 用
  `kukuqi666/TVboxOSC`，但注意：仅 arm64、体量 243 MB、捆带大量第三方 jar 与成人/代理资源
  （`website/tvbox-config/R18.json`、`qist` 下 `sing-box`/`xray`），发版前必须清干净。

改造落点统一是"**换一个默认配置地址**"：`type: 1` + `api` 指向
`http://<内网IP>:18091/api/v1/tvbox/vod`，或直接填 `/api/v1/tvbox/config` 整份配置。

## 8. 影视墙接口 `/api/v1/tvbox/wall`（CineWall 专用增强）

给自家 TV 端一次拿整墙的能力，避免盒子按分类多次请求：

```
GET /api/v1/tvbox/wall?limit=18&rows=latest,movie,tv,top
→ {"code":1,"msg":"影视墙","classes":[...],
   "rows":[{"key":"latest","title":"最新入库","count":18,"items":[{...vod 行...}]}, ...]}
```

- 四个货架：`latest`（最新入库）、`movie`（电影）、`tv`（剧集）、`top`（按 TMDB 评分倒序）
- 每个 `items` 元素是 `detail=True` 的 vod 行，因此**自带 `vod_play_from` / `vod_play_url`**，
  客户端点海报可直接进详情，不必二次请求
- 新增 `vod_backdrop`：TMDB 横版剧照的绝对地址，TV 端沉浸式背景用它
  （普通 CMS 源只有竖版 `vod_pic`，给不出这个字段）
- 只输出 `enrichment_status=matched` 的条目，未刮削的不进墙
