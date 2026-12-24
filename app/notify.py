"""Server酱 推送（自动适配 Turbo / Server酱³ / Server酱 Max）."""
import re, threading
import requests
from . import config

TITLE_MAX = 32  # Server酱 Turbo 标题最长 32 字符


def provider_of(sendkey):
    key = (sendkey or "").strip()
    if key.startswith("scx-"):
        return "Server酱 Max"
    if key.lower().startswith("sctp"):
        return "Server酱³"
    return "Server酱 Turbo"


def resolve_url(sendkey):
    key = (sendkey or "").strip()
    if not key:
        raise ValueError("未配置 Server酱 SendKey")
    if key.startswith("scx-"):
        m = re.match(r"^scx-([0-9]{1,19})-(.+)$", key)
        if not m:
            raise ValueError("Server酱 Max 的 SendKey 格式不正确（应为 scx-<UID>-...）")
        return f"https://{m.group(1)}.max.ft07.com/{key}.send"
    if key.lower().startswith("sctp"):
        m = re.match(r"^sctp(\d+)t", key, re.I)
        if not m:
            raise ValueError("Server酱³ 的 SendKey 格式不正确（应为 sctp<UID>t...）")
        return f"https://{m.group(1)}.push.ft07.com/send/{key}.send"
    return f"https://sctapi.ftqq.com/{key}.send"


def _clean_title(title):
    t = re.sub(r"[\r\n]+", " ", str(title or "")).strip()
    return t[:TITLE_MAX] or "神眸录像归档通知"


def send(cfg, title, desp="", timeout=12):
    push = cfg.get("push") or {}
    key = (push.get("sendkey") or "").strip()
    if not key:
        return False, "未配置 Server酱 SendKey"
    try:
        url = resolve_url(key)
    except Exception as e:
        return False, str(e)
    try:
        r = requests.post(url, data={"title": _clean_title(title), "desp": desp or ""}, timeout=timeout)
        try:
            data = r.json()
        except Exception:
            data = {}
        if r.status_code == 200 and data.get("code") == 0:
            return True, str(data.get("message") or "发送成功")
        msg = data.get("message") or data.get("msg") or r.text[:160]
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
    key = push.get("sendkey") or ""
    base = _base_url(cfg)
    desp = "\n\n".join([
        "Server酱推送配置成功，后续有**新录像入库**、**任务失败**或**磁盘告警**时会通过这里通知你。",
        f"**推送通道**：{provider_of(key)}",
        f"**网页地址**：{base or '未配置'}",
        _link_line(cfg, "#overview", "点击打开神眸录像归档"),
    ])
    return send(cfg, "【神眸归档】测试推送", desp)


def notify_async(cfg, title, desp):
    threading.Thread(target=send, args=(cfg, title, desp), daemon=True).start()


def notify_new_recording(cfg, rec):
    push = cfg.get("push") or {}
    if not push.get("notify_recording", True) or not (push.get("sendkey") or "").strip():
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
    if not push.get("notify_failure", True) or not (push.get("sendkey") or "").strip():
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
    if not push.get("notify_disk_warning", True) or not (push.get("sendkey") or "").strip():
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
