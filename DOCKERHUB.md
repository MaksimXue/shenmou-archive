# 神眸录像归档服务（Shenmou Archive）

把**神眸摄像头**（BC22E 等）TF 卡里的**事件片段**、**手动指定时段录像**自动或手动导出到 NAS，并通过网页管理、在线播放、下载；支持 Server酱推送、平台访问密码与移动端浏览器。

- 纯 Linux 容器：`python:3.12-slim` + `ffmpeg`（**linux/amd64**，适配绿联 DX4600 等 x86 NAS）
- 不依赖神眸官方 PC 客户端：容器内直接完成神眸云端登录、事件查询、RMP/SFU 拉流与 MP4 封装
- 只需要出站网络（神眸云端 / SFU），网页端口默认 `8080`，仅建议在局域网或带认证的反向代理后使用
- 所有配置和录像保存在挂载卷 `/data`，升级镜像不丢数据


---

## 功能

| 模块 | 说明 |
|---|---|
| 事件自动导出 | 定时轮询事件列表，保存抓拍图和 `events.json`，把同一时间窗合并成一次下载；新事件让时间窗变长时自动替换旧的较短片段；可开启下载后自动生成兼容预览 |
| 手动时段导出 | 手动选择任意日期和起止时间（精确到秒）导出录像；支持进度与中途取消 |
| 录像库 | 事件片段与手动时段分目录存储；缩略图、类型分段、事件类型多选、日期范围与快捷选项、20/50/100 分页；在线播放、下载、删除 |
| 兼容播放 | 原文件为 HEVC(H.265)+AAC；可一键转 720p H.264 兼容预览并与原文件切换；倍速 0.5x–3x、上一段/下一段、手机横屏自动全屏 |
| 自动保留 | 自定义保留天数与空间上限（0 表示不限制），到期自动删除最旧录像（含缩略图与预览），锁定项受保护，不重复下载已清理事件 |
| 收藏锁定与备注 | 录像可锁定并添加备注，锁定项不会被自动保留策略删除 |
| 时间轴 | 按日期查看事件抓拍图与时间线，点击定位播放 |
| 只读分享链接 | 生成带有效期的签名链接，无需平台密码只读播放/下载指定录像或当前筛选结果 |
| 稳定与对账 | 瞬时错误自动重试、转码预览独立线程不阻塞下载、启动核对数据库与磁盘并提示清理 |
| 任务中心 | 事件扫描独立状态行（最近扫描时间/结果/下次扫描时间）；任务按类型/状态/时间/关键词筛选与分页、进度、取消、失败重试、播放 |
| 消息推送 | Server酱（自动识别 Turbo / Server酱³ / Server酱 Max）；新增录像入库、任务失败、磁盘告警推送带跳转链接的消息；保存配置后自动发测试推送 |
| 平台访问密码 | 设置后打开网页需先输入密码才能查看录像；接口和视频流均受保护；修改密码后旧登录自动失效 |
| 移动端适配 | 手机浏览器自适应布局 |

---

## 快速部署

### 方式一：Docker Compose（推荐）

在 NAS 上新建目录并放入 `docker-compose.hub.yml`（可只保留这一个文件）：

```bash
mkdir -p /volume1/docker/shenmou-archive && cd /volume1/docker/shenmou-archive
# 从仓库下载 docker-compose.hub.yml，或手动创建下面内容
docker compose -f docker-compose.hub.yml pull
docker compose -f docker-compose.hub.yml up -d
```

`docker-compose.hub.yml` 核心内容：

```yaml
services:
  shenmou-archive:
    image: xuemengjie1996/shenmou-archive:latest
    container_name: shenmou-archive
    restart: unless-stopped
    ports:
      - "8080:8080"
    volumes:
      - ./data:/data
    environment:
      TZ: Asia/Shanghai
      DATA_DIR: /data
```

### 方式二：固定版本标签（推荐生产使用）

每个发布版本都有独立标签（`latest` 永远指向最新版）：

```yaml
image: xuemengjie1996/shenmou-archive:1.5.1
```

查看已发布版本：Docker Hub 仓库的 **Tags** 页。升级时把版本号改成新版本，再执行：

```bash
docker compose -f docker-compose.hub.yml pull
docker compose -f docker-compose.hub.yml up -d --force-recreate
```

### 方式三：docker run

```bash
docker run -d --name shenmou-archive --restart unless-stopped \
  -p 8080:8080 -v /volume1/docker/shenmou-archive/data:/data \
  -e TZ=Asia/Shanghai -e DATA_DIR=/data \
  xuemengjie1996/shenmou-archive:latest
```

启动后浏览器打开 `http://NAS_IP:8080`。如果页面空白或异常，先核对设置页底部“版本与系统信息”；升级后强制刷新一次页面。

---

## 首次配置（必填项与获取方法）

所有配置都在网页左侧 **设置** 页填写并点“保存设置”，**统一保存在 `/data/config.json`**，手机/电脑访问同一个地址共享同一份配置；不需要 `.env`，也不再用环境变量存账号密码。

### 1. 神眸账号与密码（必填）

| 项 | 填什么 | 获取方法 |
|---|---|---|
| 神眸账号（手机号） | 神眸 App 登录手机号 | 你平时登录“神眸”App 使用的手机号和密码 |
| 密码 | 神眸 App 登录密码 | 登录密码；只保存在 `/data/config.json`（转为 MD5 存储，明文不落盘） |
| 设备序列号 SN | 形如 `86xxxxxxxxxxxxxxxxx` | 神眸 App 设备详情/设备信息中的 SN。**一般不用手填**：账号密码填好后点“测试连接”会自动获取并回填；账号下有多台设备时才需要填写以指定归档哪一台 |
| ProductKey | 设备对应的产品 Key | 同上，测试连接后自动回填；也可在 PC 客户端日志或设备接口返回中查看 |

填写账号密码后点 **测试连接**（不需要先保存即可测试），成功会显示设备型号、SN 与固件版本；SN/ProductKey 留空时会从账号设备列表自动获取，再点 **保存设置** 即可。

### 2. 平台访问密码（强烈建议设置）

路径：**设置 → 平台访问密码**。输入≥4 位新密码保存即可；设置后所有设备打开网页都必须先输入该密码，录像流、下载、缩略图和 API 都会校验登录状态。

忘记密码：在 NAS 上编辑 `./data/config.json`，删除 `"auth"` 字段（或清空其中 `password_hash`）后执行 `docker compose restart`，重新打开网页即可无需密码进入并重设。

### 3. Server酱消息推送（可选）

路径：**设置 → 消息推送（Server酱）**。

1. 打开 <https://sct.ftqq.com>，用微信扫码登录 → 生成并复制 **SendKey**；
2. 把 SendKey 粘贴到设置页；
3. **网页访问地址** 填写手机能打开的地址，例如 `http://你的NAS地址:8080`，或你自己的反向代理域名 `https://你的域名`（推送里的链接会用到）；
4. 勾选“新增录像时推送”“任务失败时推送”，点 **保存设置**。当 SendKey 或地址发生变化时会自动发一条测试推送。

自动识别三种 Key：`SCT…`（Server酱 Turbo）、`sctp<UID>t…`（Server酱³，地址自动用 `UID.push.ft07.com`）、`scx-<UID>-…`（Server酱 Max）。免费额度约每天 5 条，事件多时建议只开需要的开关。

### 4. 导出与保留（可选）

- **事件自动轮询**：轮询间隔分钟、回看天数、片段前后余量、合并间隔（两个事件间隔小于该秒数时合并为一个连续片段）。
- **事件片段自动转预览**：开启后事件录像下载完成自动生成 720p H.264 兼容预览，方便手机浏览器直接播放（转码使用独立线程，不阻塞事件扫描与下载）。
- **失败自动重试**：默认对超时/断连/鉴权等瞬时错误自动重排 2 次，可在设置中改为 0–3；TF 卡已覆盖等永久错误不会重试。
- **只读分享链接**：播放器「分享此录像」或录像库「分享当前筛选」生成 1–30 天有效期的签名链接，对方无需平台密码即可只读播放/下载，范围严格限定；修改平台密码或在设置中「撤销全部分享链接」会使旧链接立即失效。
- **自动保留**：设置保留天数和/或录像占用空间上限（0 表示不限制），到期自动删除最旧录像并在磁盘紧张时推送告警。
- **TF 卡容量提醒**：小容量 TF 卡（如 16GB）可能只保留最近十几小时录像，超出范围的时段设备不会返回数据；建议换 128/256GB 卡或按事件导出为主。

---

## 目录与数据（容器内 `/data`）

```
/data/
├─ config.json          全部配置（账号、密码MD5、推送Key、平台密码哈希、计划等）
├─ archive.db           SQLite：任务、录像索引、事件窗口
├─ events/<SN>/<日期>/  clips/*.mp4（事件片段）、snapshots/*.jpg（抓拍图）、events.json
├─ recordings/<SN>/<日期>/  手动时段录像
├─ thumbs/              缩略图
├─ previews/            720p H.264 兼容预览
└─ tmp/                 下载临时目录
```

备份/迁移只需要备份整个 `data` 目录。

---

## 环境变量

| 变量 | 说明 | 默认 |
|---|---|---|
| `TZ` | 时区 | `Asia/Shanghai` |
| `DATA_DIR` | 数据目录 | `/data` |
| `SM_DEVICE` | 可选：默认设备 SN（一般留空，测试连接后自动回填） | 空 |
| `SM_PRODUCT_KEY` | 可选：默认 ProductKey（一般留空，测试连接后自动回填） | 空 |

神眸账号、密码、Server酱 SendKey、平台密码均只在网页“设置”中维护，**不读取环境变量**。

---

## 常见问题

- **打开网页需要登录 / 空白**：若已设置平台访问密码，先出现登录页属正常；输入设置的平台密码。若空白且无登录框，确认镜像版本与反向代理缓存，刷新页面或清理浏览器缓存。
- **测试连接失败**：核对神眸账号密码；确认容器能出站访问 `api-cn.superacme.com:443`、`47.110.227.144:8889` 及 SFU UDP 端口。
- **任务提示“设备未返回视频数据”**：该时段已超出 TF 卡保存范围、设备离线，或正被官方客户端占用（同一设备同时只能拉一路流）。
- **任务失败 / 新增录像通知**：在设置中填好 Server酱 SendKey，保存后自动测试。
- **浏览器无法播放原视频**：HEVC 支持因浏览器而异，在播放器点“生成兼容预览 (720p H.264)”。
- **手机浏览器打开异常**：建议使用 Chrome、Edge 或手机自带浏览器；若页面空白，先强制刷新或清理浏览器缓存后重试。
- **拉取 `latest` 后版本仍是旧的**：常见于 NAS 上的 Docker 镜像加速器缓存了 `latest` 标签，或只重启没有重建容器。可改用固定版本标签拉取（如 `docker pull xuemengjie1996/shenmou-archive:1.5.1`）或指定 digest；用 `docker image inspect xuemengjie1996/shenmou-archive:latest --format '{{.RepoDigests}}'` 核对 digest 是否与 Docker Hub Tags 页上 `latest` 一致，再 `up -d --force-recreate`。

## 版本标签

- `latest`：最新版本
- `1.5.1` / `1.5.0` / `1.4.3` / `1.4.2` / `1.4.1` / `1.4.0`：各版本固定标签（只保留数字版本号，不带 `v` 前缀）

当前版本可在网页 **设置 → 版本与系统信息** 或 `GET /api/health` 查看。
