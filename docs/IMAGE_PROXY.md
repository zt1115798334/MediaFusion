# 海报缓存代理（/api/v1/img）

源站海报（饭太硬、多仓聚合出来的 CMS 站点）对电视端有三个硬伤：**1–2 MB 的大图、慢、防盗链直接 403**。
这个接口把三者一次性解决：服务端抓一次、裁到电视需要的宽度、存本地盘，之后所有设备都走局域网。

## 1. 契约

```
GET /api/v1/img?u=<url-encoded 源图 URL>&w=480&q=78
```

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `u` | 是 | 源图 URL，必须 urlencode；只接受 `http(s)` |
| `w` | 否 | 目标宽度像素，默认 480，允许 64–1280；只缩小不放大 |
| `q` | 否 | JPEG 质量，默认 78，允许 30–95 |

返回 `image/jpeg` + `Cache-Control: public, max-age=604800` + `ETag`。
抓不到时返回 **404**，`detail` 里带原因（比如 `source returned HTTP 403`、`source is not an image`）。

配套管理接口：

| 路由 | 用途 |
| --- | --- |
| `GET /api/v1/img/stats` | 文件数、占用字节、命中/未命中、命中率 |
| `POST /api/v1/img/cleanup?max_age_days=&max_bytes=` | 按时间和容量清理 |

## 2. 防盗链怎么破的

真实站点的规则互相矛盾，所以按两步走：

1. 先发**同源 Referer**（`https://<图站域名>/`，模拟从它自己页面点进来的请求）—— 大多数站认这个；
2. 若回 `401 / 403 / 422`，**去掉 Referer 再发一次** —— 豆瓣系就是这种：带任何 Referer 都拒，空 Referer 才放。

UA 固定伪装成 Android SmartTV 的 Chrome。连续失败会记 5 分钟负缓存，滚动到同一张坏图不会反复打源站。

## 3. 实现约束（和仓库其余部分一致）

- 共享一个 `httpx.AsyncClient`：每图一个 client 等于每图一次 TLS 握手，这是当初“单张海报 6 秒”的根因；
- 下载并发受信号量约束（默认 6），整墙 40 张不会把源站打挂；
- 原子写（`*.jpg.tmp` → `rename`），断流不会留下半张 JPEG 被当成缓存命中；
- 超过容量上限按最旧 mtime 淘汰，磁盘不会被撑爆；
- 安全边界：拒绝 `file:` 等非 http(s)、拒绝回环/链路本地/云元数据地址（`127.0.0.1`、`169.254.169.254`），私网地址默认放行（局域网 CMS 源）但可关。

## 4. 配置项（`.env`）

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `IMG_CACHE_DIR` | `./data/imgcache` | 缓存目录 |
| `IMG_CACHE_MAX_BYTES` | `2 GiB` | 容量上限 |
| `IMG_CACHE_MAX_AGE_DAYS` | `60` | 过期天数（清理用） |
| `IMG_CLIENT_CACHE_SECONDS` | `604800` | 返回给客户端的 `Cache-Control` |
| `IMG_DEFAULT_WIDTH` | `480` | 电视墙卡片宽度 |
| `IMG_DEFAULT_QUALITY` | `78` | JPEG 质量 |
| `IMG_FETCH_TIMEOUT_SECONDS` | `15` | 单图抓取超时 |
| `IMG_FETCH_CONCURRENCY` | `6` | 并发抓取数 |
| `IMG_ALLOW_PRIVATE_HOSTS` | `true` | 是否允许私网图源 |

## 5. 客户端怎么用

`GET /api/v1/tvbox/config` 里已经带好模板，客户端不用手填：

```json
{
  "imgProxy": "http://192.168.1.11:18091/api/v1/img?w=480&u=",
  "imgProxyWidth": 480,
  "imgProxyBackdropWidth": 780
}
```

把源站海报 URL urlencode 后拼在 `imgProxy` 尾部即可：

```
海报 https://pic.example.com/a b.jpg  →  http://192.168.1.11:18091/api/v1/img?w=480&u=https%3A%2F%2Fpic.example.com%2Fa%20b.jpg
```

- **CineWall**：读到 `imgProxy` 后，所有**远程** CMS 海报改走代理；本机 `/artwork/…` 海报仍直连（本来就是本地文件）。
- **TVBox 分支客户端**：不认识 `imgProxy` 键，忽略即可，不影响加载原配置。

## 6. 实测（TMDB w1280 原图，2026-12-30）

| 指标 | 结果 |
| --- | --- |
| 原图 | 749,833 B |
| 代理后（w=480） | 79,333 B（**-89.4%**） |
| 尺寸 | 480×720 JPEG，比例正确 |
| 冷启动（含抓取+解码+缩放+落盘） | 2.14 s |
| 磁盘命中 | 0.01 s |
| 命中率（20 次墙渲染后） | 94%+ |

豆瓣图源属于“带 Referer 一律 422”的类型，靠第 2 步的空 Referer 兜住；这一步由 `test_referer_is_dropped_when_the_source_refuses_it` 覆盖。
