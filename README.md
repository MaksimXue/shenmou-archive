# 神眸录像归档服务（Shenmou Archive）

把神眸摄像头（BC22E 等）TF 卡里的**事件片段**和**手动指定时段录像**自动或手动导出到 NAS，并提供一个网页平台管理、在线播放与下载。

- 纯 Linux 容器（`python:3.12-slim` + `ffmpeg`，amd64），适配绿联 DX4600（N5105 / 16GB / UGOS Pro）
- 不依赖神眸官方 PC 客户端：直接复用逆向得到的云端 REST + MQTT + SFU/KCP 隧道协议
- 仅出站访问外网，无需暴露端口到公网（只需局域网访问 Web 端口 8080）

## 功能

| 模块 | 说明 |
|---|---|
| 录像库 | 事件片段与手动时段分开放；缩略图、类型分段、事件类型多选（按已归档标题动态生成）、日期范围默认当天与快捷选项、仅看收藏、筛选即时生效、20/50/100 分页；卡片操作含播放/下载/收藏/更多（分享、备注、删除） |
| 浏览器播放 | 直接播放原始 HEVC(H.265) MP4；可一键生成 720p H.264 兼容预览并与原文件切换；倍速 0.5x–3x、上一段/下一段、手机横屏自动全屏 |
| 事件自动导出 | 定时轮询事件列表 → 保存抓拍图与 `events.json` → 合并同一时间窗 → 下载为带声音 MP4；新事件使时间窗变长时自动替换并删除旧的较短片段；瞬时错误自动重试（次数可配置）；转码预览独立线程，不阻塞扫描与下载；可开启下载后自动生成兼容预览 |
| 时间轴 | 按日期查看事件抓拍图与时间线，可直接定位播放对应事件片段或手动时段 |
| 收藏与备注 | 录像卡片与播放器支持收藏（心形按钮）和备注，收藏项不会被自动保留策略删除 |
| 只读分享链接 | 分享弹窗可选 1 天 / 7 天 / 30 天 / 365 天 / 永久有效，可设置 4 位查看码（对方打开链接需先输入查看码）；对方无需平台密码即可只读查看、播放与下载；设置页可管理链接列表、访问情况、取消或删除 |
| 日志与诊断 | 设置页可查看最近运行日志并导出脱敏诊断包（版本、配置、任务、日志） |
| PWA | 支持添加到手机主屏幕，带图标与离线壳 |
| 启动对账 | 启动时核对数据库与磁盘，标记文件丢失记录并提示未登记孤儿文件，可在概览页确认清理 |
| 手动时段导出 | 位于概览页「当前任务」下方，手动选择某天某时段（精确到秒）导出为手动时段片段；支持任务进度与中途取消（已下载部分自动保存） |
| 自动保留 | 自定义保留天数与空间上限（0 表示不限制），到期自动删除最旧录像（含缩略图与预览），已收藏录像受保护，不重复下载已清理事件 |
| 任务中心 | 事件自动扫描独立状态行（最近扫描时间/结果/下次扫描时间）；任务类型、状态、时间、关键词筛选与 20/50/100 分页；实时进度、取消、失败重试、播放已生成录像、清理 |
| 消息推送 | PushPlus（推送加，markdown 模板），可选微信公众号或 PushPlus App 通道；新增录像、任务失败、磁盘告警推送，带网页跳转链接；配置后自动发测试推送 |
| 平台访问密码 | 可设置/修改访问密码，打开网页需先登录，接口与视频流均受保护；同一设备连续失败 5 次锁定登录 30 分钟 |
| 移动端适配 | 手机浏览器自适应（导航、筛选栏、卡片、表单、播放器） |
| 设置页 | 账号密码、设备 SN / ProductKey、自动导出、自动清理、推送、平台密码、分享链接管理、日志与诊断；各模块独立保存 |

## 目录结构

```
service/
├─ app/
│  ├─ main.py          FastAPI 路由、Range 流媒体、配置接口
│  ├─ worker.py        任务队列 + 定时调度（事件轮询、自动保留）+ 任务执行
│  ├─ events.py        事件查询、抓拍图、events.json、时间窗合并
│  ├─ vod.py           RMP VOD 流式下载器（KCP 隧道/ACK/消息解析/帧重组/ffmpeg 合成）
│  ├─ auth.py          登录/token 管理、自动重登、设备查找
│  ├─ config.py        配置与路径（含平台密码哈希）
│  ├─ notify.py        PushPlus 推送
│  ├─ db.py            SQLite（tasks / recordings / event_windows / meta）
│  ├─ sm_client.py     神眸云端 REST 签名客户端
│  ├─ rmp_sfu.py       SFU publish/subscribe 协商
│  ├─ rmp_mqtt.py      MQTT/TLS 信令客户端
│  └─ static/          网页前端（单页应用）
├─ data/               运行数据（Docker 中挂载为 /data）
├─ Dockerfile
├─ docker-compose.yml
├─ requirements.txt
└─ .env.example
```

## 数据目录（容器内 `/data`）

```
/data/
├─ archive.db                    任务、录像索引、事件窗口
├─ config.json                   网页设置（含账号 MD5 密码）
├─ events/<SN>/<日期>/
│  ├─ clips/<开始>-<结束>_<事件类型>.mp4
│  ├─ snapshots/*.jpg
│  └─ events.json
├─ recordings/<SN>/<日期>/
│  └─ <起>-<止>.mp4              手动时段
├─ thumbs/                       缩略图
├─ previews/                     720p H.264 兼容预览
└─ tmp/                          下载临时目录
```

## 部署到绿联 DX4600（UGOS Pro）

推荐把整个 `service` 目录放到 NAS 共享目录（例如 `/volume1/docker/shenmou-archive`，请按实际路径调整）。

### 方式 A：NAS 上直接构建（需可访问外网）

SSH 登录 NAS 后：

```bash
cd /volume1/docker/shenmou-archive
cp .env.example .env        # 账号密码在启动后到网页“设置”里填写
docker compose up -d --build
```

### 方式 B：电脑上构建镜像再导入 NAS（NAS 不方便拉取基础镜像时）

在装有 Docker Desktop 的电脑上，进入 `service` 目录：

```bash
docker buildx build --platform linux/amd64 -t shenmou-archive:latest --load .
docker save shenmou-archive:latest | gzip > shenmou-archive.tar.gz
```

把 `shenmou-archive.tar.gz`、`docker-compose.yml` 传到 NAS 同一目录，SSH 执行：

```bash
gunzip -c shenmou-archive.tar.gz | docker load
docker compose up -d        # compose 中 image 已是 shenmou-archive:latest
```

### 方式 C：UGOS Docker 界面

1. 应用中心确认已安装“Docker”；
2. 镜像 → 导入 `shenmou-archive.tar.gz`；
3. 创建容器：镜像 `shenmou-archive:latest`，端口映射 `8080:8080`，存储卷映射 `NAS目录/data` → `/data`，环境变量可加 `TZ=Asia/Shanghai`；
4. 启动后浏览器访问 `http://NAS_IP:8080`。

> 资源占用：事件模式下内存通常 < 300MB；单个长时段下载会写盘（每 GB 流量约 1GB 临时空间用于封装，完成后自动清理 `.h265/.aac`）。DX4600 的 N5105/16GB 足够，建议把 `data` 放在有足够空间的存储池。

## 发布到 Docker Hub 后拉取部署

镜像需要用自己的 Docker Hub 账号推送（在 [hub.docker.com](https://hub.docker.com) 注册，并在 Account Settings → Personal access tokens 生成一个 **Read & Write** 权限的 Token）。

### 1) 在电脑上构建并推送（推荐，一次搞定）

需要 Docker Desktop，在 `service` 目录执行：

- Windows：运行 `scripts\build-push.ps1 -DockerHubUser 你的DockerHub用户名`（会提示 `docker login`，密码填 Access Token）
- Linux/macOS：`chmod +x scripts/build-push.sh && ./scripts/build-push.sh 你的DockerHub用户名`

等价的手动命令：

```bash
docker login
docker buildx build --platform linux/amd64 -t 你的用户名/shenmou-archive:latest --push .
```

### 2) NAS 上拉取运行

镜像已发布到 Docker Hub：`xuemengjie1996/shenmou-archive:latest`，同时每个版本都有固定标签（`1.5.1`、`1.5.0`、`1.4.3`、`1.4.2`、`1.4.1`、`1.4.0`，只保留数字版本号，推荐生产固定版本号）。完整镜像说明与配置获取方法见仓库根目录 `DOCKERHUB.md`。NAS 上只需要一个 `docker-compose.hub.yml`，不需要 `.env`：

```bash
mkdir -p /volume1/docker/shenmou-archive && cd /volume1/docker/shenmou-archive
# 只复制 docker-compose.hub.yml 过来即可；如果之前有 .env，可以直接删掉
docker compose -f docker-compose.hub.yml pull
docker compose -f docker-compose.hub.yml up -d
```

账号密码和其他设置都在启动后到网页“设置”里填写（保存在 `./data/config.json`）。只有想把镜像换成别的用户名或 tag 时，才需要 `.env`（或直接改 compose 里的 `image:`）。

或在 UGOS Docker 界面：镜像 → 添加/拉取镜像 → 填 `你的用户名/shenmou-archive:latest`，再按方式 C 创建容器（端口 8080、卷 `data:/data`）。

之后升级只需：

```bash
docker compose -f docker-compose.hub.yml pull && docker compose -f docker-compose.hub.yml up -d --force-recreate
```

镜像版本标签：`latest`、`1.5.1`、`1.5.0`、`1.4.3`、`1.4.2`、`1.4.1`、`1.4.0`（不带 `v` 前缀）。升级后可用 `curl http://NAS_IP:8080/api/health` 核对 `version`；完整镜像说明见 `DOCKERHUB.md`。

### 3) 让 GitHub Actions 自动构建（可选）

把 `service` 目录推送到 GitHub 仓库根目录，配置仓库 Secrets：

- `DOCKERHUB_USERNAME`：Docker Hub 用户名
- `DOCKERHUB_TOKEN`：Docker Hub Access Token（Read & Write）

之后每次 push 到 main 或打 `v*` tag 会自动构建 `linux/amd64` 镜像并推送 `你的用户名/shenmou-archive:latest`（流程文件 `.github/workflows/docker-publish.yml`）。

### 国内拉取提示

Docker Hub 在部分网络环境下可能较慢或不可达：可在 NAS 的 Docker 设置里配置 registry mirror，或继续使用 `docker save` / `docker load` 离线导入（方式 B）；也可以把镜像地址换成 `ghcr.io` 等平台（需自行改标签并登录）。

## 环境变量

| 变量 | 说明 | 默认 |
|---|---|---|
| `TZ` | 时区 | `Asia/Shanghai` |
| `DATA_DIR` | 数据目录 | `/data` |
| `SM_DEVICE` | 可选：默认设备 SN（一般留空，设置页“测试连接”后自动回填） | 空 |
| `SM_PRODUCT_KEY` | 可选：默认 ProductKey（一般留空，测试连接后自动回填） | 空 |

> 神眸账号密码**只保留网页“设置 → 账号与设备”一个入口**（保存在 `/data/config.json`，密码为 MD5）。不再读取 `SM_USER` / `SM_PASSWORD` / `SM_PASS_MD5` 环境变量，`.env` 里也不用再写账号。

## 首次使用

1. 打开 `http://NAS_IP:8080`（如果已设置平台访问密码，需先输入密码）；
2. 进入 **设置**：填写神眸账号（手机号）和密码 → 点 **测试连接**，确认返回设备型号/固件（设备 SN 与 ProductKey 留空时会自动获取回填）→ 点该模块 **保存**；按需调整事件轮询、自动预览与自动清理；
3. 在 **设置 → 平台访问密码** 中设置访问密码（建议设置，防止他人进入查看监控）；
4. 在 **设置 → 消息推送** 填写 PushPlus Token、选择推送通道（微信公众号 / PushPlus App）和网页访问地址（填手机能访问的地址，如 `http://NAS_IP:8080` 或你的反向代理域名）→ 点该模块 **保存**，会自动发送一条测试推送；
5. 回到 **概览**，点 **立即扫描事件**：会保存抓拍图并把事件片段下载到 `events/`；
6. 到 **录像库** 按类型/事件类型/日期范围查询、播放、下载；HEVC 播放不了时在播放器里点 **生成兼容预览 (720p H.264)**，或在设置中开启事件片段自动转预览；
7. 在 **概览 → 手动选择时段导出** 选择日期与起止时间（精确到秒），导出到 `recordings/`。

## 配置保存位置（多设备同步）

所有配置（账号、推送、平台密码、计划等）**只保存在服务端数据目录**：容器内 `/data/config.json`（NAS 上通常是 `./data/config.json`），任务与录像索引在 `/data/archive.db`，与浏览器无关；电脑、手机访问同一个 `http://NAS_IP:8080` 看到的是同一份配置。若某台设备上配置为空，请核对地址栏是否指向了另一个服务/端口或另一个数据目录（设置页底部横条会显示“版本 / 运行时长 / 数据目录”）。分享链接记录保存在 `/data/archive.db` 的 `share_links` 表，运行日志在 `/data/logs/app.log`。

## 使用注意

- **TF 卡保留范围**：16GB 卡在 2.5K 画面下只保留约 16 小时录像，更早的时段设备不会返回数据，任务会明确提示“设备未返回视频数据”。建议更换 128/256GB TF 卡，或以事件片段自动导出为主。
- **下载速度**：固定 2 倍速（下载 1 小时录像约 30 分钟），不再提供 1x 选项。
- **文件目录**：事件片段存 `events/`、手动时段存 `recordings/`，固定默认结构，不再需要在设置里配置。
- **任务串行**：同一时间只执行一个下载任务，其它任务排队；长时段任务可随时取消，已下载部分会自动保存为“（部分）”录像。
- **浏览器兼容**：原始 MP4 为 HEVC(H.265) + AAC。Chrome/Edge 在系统支持 HEVC 时可直接播放；否则用转码预览（转码在 NAS CPU 上进行，长录像耗时较长，建议只对事件片段转码）。
- **账号安全**：账号密码保存在 `data/config.json`（密码为 MD5，与官方客户端登录方式一致）；请勿把 `data` 目录或抓包/日志文件分享给他人。建议仅在局域网使用，如需外网访问请放在反向代理 + HTTPS + 认证之后。登录密码连续失败 5 次会临时锁定当前设备 30 分钟；分享链接管理在“设置 → 分享链接管理”。

## 本地开发运行

```bash
# 在项目根目录
python -m venv .venv
.venv\Scripts\pip install -r service\requirements.txt
set DATA_DIR=service\data
cd service
..\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8080
```

## 主要 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/overview` | 概览：统计、磁盘、当前任务、计划 |
| POST | `/api/test-device` | 登录并获取设备信息 |
| GET/POST | `/api/tasks`、`/api/tasks/{id}/cancel` | 任务列表、取消 |
| POST | `/api/scan` | 手动扫描事件（可传 `dates`） |
| POST | `/api/export/range` | 手动时段导出 `{date,start_time,end_time}` |
| GET | `/api/recordings` | 录像列表（`kind=all/event/range`、`date_from`、`date_to`、`labels`、`page`、`page_size`；返回 `label_options`） |
| GET | `/api/recordings/{id}/stream` | 支持 Range 的在线播放（原文件） |
| GET | `/api/recordings/{id}/preview-stream` | 720p H.264 预览播放 |
| GET | `/api/recordings/{id}/download` | 下载原文件 |
| POST | `/api/recordings/{id}/preview` | 提交转码预览任务（可传 `regenerate: true` 重新生成） |
| DELETE | `/api/recordings/{id}/preview` | 删除兼容预览（保留原录像） |
| DELETE | `/api/recordings/{id}` | 删除录像 |
| GET/PUT | `/api/config` | 读取/保存设置 |
| POST | `/api/service/state` | 启动/暂停后台自动服务 `{enabled: true/false}` |
| GET/POST | `/api/auth/status`、`/api/auth/login`、`/api/auth/logout` | 平台访问密码状态、登录、退出 |
| POST | `/api/auth/password` | 设置/修改平台访问密码 `{current_password, new_password}` |
| POST | `/api/push/test` | 发送 PushPlus 测试推送 |
| GET | `/api/scan/status` | 事件自动扫描状态（最近扫描时间/结果/下次扫描时间） |
| POST | `/api/tasks/{id}/retry` | 重试失败的下载/转码任务（已自动重排的任务会拒绝手动重试） |
| GET | `/api/events?date=` | 某天事件元数据（含抓拍图与片段文件名） |
| GET | `/api/events/days` | 有事件记录的日期与数量 |
| GET | `/api/timeline?date=` | 某天事件抓拍与录像合并时间线 |
| PUT | `/api/recordings/{id}/meta` | 设置收藏与备注 `{locked, note}` |
| GET | `/api/reconcile` | 最近一次启动对账结果（丢失记录 / 孤儿文件） |
| POST | `/api/reconcile/clean-orphans`、`/api/reconcile/remove-missing` | 清理未登记文件 / 清理文件丢失记录 |
| POST | `/api/share/create` | 生成只读分享链接 `{scope, rid, days, code, date_from, date_to, kind, labels, locked}`（`days` 可选 1/7/30/365，0 为永久有效；`code` 为查看码，可留空） |
| GET | `/api/share/links` | 分享链接列表（有效期、查看码、状态、访问次数、最近访问，含 url） |
| PUT | `/api/share/links/{id}` | 修改单条分享链接 `{days / expires_at, revoked, note}` |
| DELETE | `/api/share/links/{id}` | 删除单条分享记录（链接同步失效） |
| POST | `/api/share/revoke` | 撤销全部分享链接（旧链接立即失效） |
| POST | `/api/share/delete-all` | 删除全部分享链接记录（链接立即失效） |
| GET | `/api/logs?lines=`、`/api/diagnostics` | 最近运行日志 / 下载脱敏诊断包（zip） |
| GET | `/manifest.webmanifest`、`/sw.js` | PWA 清单与 Service Worker |
| GET | `/share/{token}`、`/api/share/data?share=&code=` | 只读分享页与分享数据（无需平台密码；设置查看码时需带 `code`） |
| GET | `/api/share/meta?share=`、`POST /api/share/verify` | 查询分享是否需要查看码 / 校验查看码 |
| GET | `/api/share/stream/{id}`、`preview-stream/{id}`、`download/{id}`、`thumb/{id}` | 分享范围内的播放/下载/缩略图（需携带 `share` 令牌，有查看码时还需 `code`） |

## 故障排查

- **测试连接失败**：检查账号密码、NAS 是否能访问 `api-cn.superacme.com`（443）、`47.110.227.144:8889` 及 SFU 节点 UDP 8000 出站。
- **任务提示无视频数据**：该时段超出 TF 卡保留范围、设备离线或正在被官方客户端占用（同时只能一路拉流）。
- **“未收到完成信令”**：录像已成功保存，只是设备提前结束推流（常见于请求范围超过可回放终点）；不影响文件播放。
- **修改设置后不生效**：设置保存后调度立即生效；账号/设备变更后建议点一次“测试连接”。
