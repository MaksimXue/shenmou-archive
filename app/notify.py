"""PushPlus 推送（推送加，https://www.pushplus.plus/）."""
import re, threading
import requests
from . import config

API_URL = "https://www.pushplus.plus/send"
TITLE_MAX = 100        # PushPlus 标题最长 100 字符
CONTENT_MAX = 20000    # PushPlus 正文长度上限，超出会被截断
CHANNELS = {"wechat": "微信公众号", "app": "PushPlus App"}
DEFAULT_CHANNEL = "wechat"


def provider_of(token):
    return "PushPlus" if (token or "").strip() else ""


def normalize_channel(channel):
    c = str(channel or "").strip().lower()
    return c if c in CHANNELS else DEFAULT_CHANNEL


def channel_label(channel):
    return CHANNELS[normalize_channel(channel)]


def _clean_title(title):
    t = re.sub(r"[\r\n]+", " ", str(title or "")).strip()
    return t[:TITLE_MAX] or "神眸录像归档通知"


def send(cfg, title, desp="", timeout=12):
    push = cfg.get("push") or {}
    token = (push.get("token") or "").strip()
    if not token:
        return False, "未配置 PushPlus Token"
    payload = {
        "token": token,
        "title": _clean_title(title),
        "content": (str(desp or "") or _clean_title(title))[:CONTENT_MAX],
        "template": "markdown",
        "channel": normalize_channel(push.get("channel")),
    }
    try:
        r = requests.post(API_URL, json=payload, timeout=timeout)
        try:
            data = r.json()
        except Exception:
            data = {}
        if r.status_code == 200 and str(data.get("code")) == "200":
            return True, str(data.get("msg") or "发送成功")
        msg = data.get("msg") or data.get("message") or r.text[:160]
        detail = data.get("data")
        if detail and isinstance(detail, str) and detail != msg:
            msg = f"{msg}（{detail}）"
        return False, f"HTTP {r.status_code} {msg}"
    except Exception as e:
        return False, f"请求失败: {str(e)[:180]}"


def _base_url(cfg):
    push = cfg.get("push") or {}
    base = (push.get("base_url") or "").strip().rstrip("/")
    if base and not re.match(r"^https?://", base, re.I):
        base = "http://" + base
    return base


def _link_line(cfg, anchor, text):
    base = _base_url(cfg)
    if not base:
        return "（未配置网页访问地址，无法生成跳转链接）"
    return f"[{text}]({base}/{anchor.lstrip('/')})"


def send_test(cfg):
    push = cfg.get("push") or {}
    base = _base_url(cfg)
    desp = "\n\n".join([
        "PushPlus 推送配置成功，后续有**新录像入库**、**任务失败**或**磁盘告警**时会通过这里通知你。",
        f"**推送通道**：{provider_of(push.get('token')) or 'PushPlus'}（{channel_label(push.get('channel'))}）",
        f"**网页地址**：{base or '未配置'}",
        _link_line(cfg, "#overview", "点击打开神眸录像归档"),
    ])
    return send(cfg, "【神眸归档】测试推送", desp)


def notify_async(cfg, title, desp):
    threading.Thread(target=send, args=(cfg, title, desp), daemon=True).start()


def notify_new_recording(cfg, rec):
    push = cfg.get("push") or {}
    if not push.get("notify_recording", True) or not (push.get("token") or "").strip():
        return
    kind = rec.get("kind") or "event"
    kind_label = {"event": "事件片段", "range": "手动时段"}.get(kind, "录像")
    start = rec.get("start_ts") or 0
    end = rec.get("end_ts") or 0
    span = ""
    try:
        s = config.ts_to_local(start).strftime("%m-%d %H:%M:%S")
        e = config.ts_to_local(end).strftime("%H:%M:%S")
        span = f"{s} ~ {e}"
    except Exception:
        span = "-"
    dur = float(rec.get("duration") or 0)
    size_mb = float(rec.get("size") or 0) / 1048576.0
    res = f"{rec.get('width')}×{rec.get('height')}" if rec.get("width") else "-"
    title = f"神眸{kind_label}：{rec.get('title') or ''}"
    desp = "\n\n".join([
        f"**类型**：{kind_label}",
        f"**标题**：{rec.get('title') or '-'}",
        f"**时间**：{span}",
        f"**时长 / 大小**：{dur:.1f} 秒 / {size_mb:.2f} MB",
        f"**分辨率**：{res}",
        _link_line(cfg, "#library", "点击打开录像库查看"),
    ])
    notify_async(cfg, title, desp)


def notify_task_failed(cfg, task, error):
    push = cfg.get("push") or {}
    if not push.get("notify_failure", True) or not (push.get("token") or "").strip():
        return
    type_label = {"event": "事件下载", "range": "手动导出",
                  "preview": "转码预览", "scan": "事件扫描"}.get(task.get("type"), task.get("type"))
    title = f"任务失败：{task.get('title') or ''}"
    desp = "\n\n".join([
        f"**类型**：{type_label}",
        f"**任务**：{task.get('title') or '-'}",
        f"**错误信息**：{str(error or '')[:600]}",
        f"**时间**：{config.now_local().strftime('%Y-%m-%d %H:%M:%S')}",
        _link_line(cfg, "#tasks", "点击打开任务中心查看"),
    ])
    notify_async(cfg, title, desp)


def notify_disk_warning(cfg, pct, freed=0, count=0, usage=None):
    push = cfg.get("push") or {}
    if not push.get("notify_disk_warning", True) or not (push.get("token") or "").strip():
        return
    title = "【神眸归档】磁盘告警"
    lines = [f"**磁盘使用率**：{pct}%"]
    if usage:
        lines.append(f"**可用 / 总容量**：{usage.free / 1073741824:.1f} GB / {usage.total / 1073741824:.1f} GB")
    if count:
        lines.append(f"**自动清理**：已删除 {count} 条最旧录像，释放 {freed / 1048576:.1f} MB")
    else:
        lines.append("**自动清理**：未删除录像（未设置保留天数/空间上限，或暂无到期录像）")
    lines.append("建议到“设置 → 存储与下载”配置保留天数或空间上限，或手动清理旧录像。")
    lines.append(_link_line(cfg, "#library", "点击打开录像库"))
    notify_async(cfg, title, "\n\n".join(lines))
