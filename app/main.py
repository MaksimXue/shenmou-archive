"""FastAPI application: web UI + REST API for the Shenmou Archive service."""
import datetime, hashlib, hmac, json, mimetypes, os, re, shutil, threading, time
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, db, events, logs, notify, reconcile, share, worker
from .auth import AccountSession, reset_login_cache, test_device_with_credentials

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
APP_VERSION = "1.7.8"
APP_START = int(time.time())


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    config.ensure_dirs()
    logs.add(f"service starting v{APP_VERSION}, data_dir={config.DATA_DIR}", source="boot")
    try:
        rec = reconcile.startup_reconcile()
        if rec.get("missing") or rec.get("orphans"):
            logs.add(f"reconcile: missing={rec.get('missing')} orphans={rec.get('orphans')}", level="WARN", source="boot")
    except Exception:
        import traceback
        traceback.print_exc()
    w = worker.get_worker()
    w.start()
    try:
        yield
    finally:
        logs.add("service stopping", source="boot")
        w.stop()


app = FastAPI(title="神眸录像归档服务", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


PUBLIC_API = ("/api/health", "/api/auth/status", "/api/auth/login")
# 只读分享端（分享页/分享数据/分享流）无需平台密码；分享创建与管理接口仍需登录
SHARE_PUBLIC_PATHS = (
    "/api/share/meta", "/api/share/verify", "/api/share/data",
    "/api/share/stream/", "/api/share/preview-stream/", "/api/share/download/", "/api/share/thumb/",
)


def _is_public_share(path: str) -> bool:
    return any(path == p or path.startswith(p) for p in SHARE_PUBLIC_PATHS)


@app.middleware("http")
async def ui_guard(request: Request, call_next):
    """平台访问密码校验 + 禁止浏览器缓存旧版前端资源。"""
    path = request.url.path
    if path.startswith("/api/") and path not in PUBLIC_API and not _is_public_share(path):
        cfg = config.load_config()
        if (cfg.get("auth") or {}).get("password_hash"):
            expected = config.session_token(cfg)
            got = request.cookies.get("sm_session") or ""
            if not expected or not hmac.compare_digest(got, expected):
                return JSONResponse({"detail": "需要登录后才能访问"}, status_code=401)
    resp = await call_next(request)
    if path == "/" or path.startswith("/static/") or path.startswith("/share/"):
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
    elif path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------- helpers ----------------
_EVENT_TITLE_RE = re.compile(r"^事件\s+\d{4}-\d{2}-\d{2}\s+[\d:]+-[\d:]+\s*(.*)$")


def _parse_title_labels(title, kind):
    """从录像标题中提取事件类型标签（如 移动检测+人形检测）。"""
    t = (title or "").replace("（部分）", "").strip()
    if kind != "event":
        return []
    m = _EVENT_TITLE_RE.match(t)
    rest = m.group(1).strip() if m else ""
    if not rest or rest == "事件":
        return []
    return [x.strip() for x in re.split(r"[+＋、,，/]", rest) if x.strip()]


def _recording_dict(r):
    d = db.row_to_dict(r)
    rid = d["id"]
    d["has_preview"] = bool(d.get("preview")) and os.path.exists(os.path.join(config.dir_previews(), d["preview"]))
    d["labels"] = _parse_title_labels(d.get("title") or "", d.get("kind") or "")
    d["partial"] = "（部分）" in (d.get("title") or "")
    d["thumb_url"] = (f"/api/recordings/{rid}/thumb"
                      if d.get("thumb") and os.path.exists(os.path.join(config.dir_thumbs(), os.path.basename(d["thumb"])))
                      else None)
    d["stream_url"] = f"/api/recordings/{rid}/stream"
    d["preview_url"] = f"/api/recordings/{rid}/preview-stream"
    d["download_url"] = f"/api/recordings/{rid}/download"
    d["existing"] = os.path.exists(d["path"])
    return d


def _parse_local(date_str, hhmm):
    y, m, d = [int(x) for x in date_str.split("-")]
    parts = str(hhmm).split(":")
    hh = int(parts[0])
    mm = int(parts[1]) if len(parts) > 1 else 0
    ss = int(parts[2]) if len(parts) > 2 else 0
    if hh == 24 and mm == 0 and ss == 0:
        dt = datetime.datetime(y, m, d, tzinfo=config.TZ8) + datetime.timedelta(days=1)
    else:
        if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
            raise ValueError("时间格式不正确")
        dt = datetime.datetime(y, m, d, hh, mm, ss, tzinfo=config.TZ8)
    return int(dt.timestamp())


# ---------------- pages ----------------
@app.get("/", response_class=HTMLResponse)
def index():
    p = os.path.join(STATIC_DIR, "index.html")
    if not os.path.exists(p):
        return HTMLResponse("<h1>UI missing</h1>")
    return FileResponse(p)


@app.get("/manifest.webmanifest")
def manifest():
    p = os.path.join(STATIC_DIR, "manifest.webmanifest")
    if not os.path.exists(p):
        raise HTTPException(404, "manifest not found")
    return FileResponse(p, media_type="application/manifest+json",
                        headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
def service_worker():
    p = os.path.join(STATIC_DIR, "sw.js")
    if not os.path.exists(p):
        raise HTTPException(404, "sw not found")
    return FileResponse(p, media_type="application/javascript",
                        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


# ---------------- overview / status ----------------
@app.get("/api/health")
def health():
    return {"ok": True, "ts": int(time.time()), "version": APP_VERSION}


@app.get("/api/overview")
def overview():
    cfg = config.load_config()
    con = db.connect()
    try:
        counts = {r["kind"]: {"count": r["c"], "size": r["s"] or 0} for r in con.execute(
            "SELECT kind, COUNT(*) c, SUM(size) s FROM recordings GROUP BY kind").fetchall()}
        total = con.execute("SELECT COUNT(*) c, COALESCE(SUM(size),0) s FROM recordings").fetchone()
        running = con.execute("SELECT * FROM tasks WHERE status='running' AND type!='scan' ORDER BY id DESC LIMIT 1").fetchone()
        queued = con.execute("SELECT COUNT(*) c FROM tasks WHERE status='queued' AND type!='scan'").fetchone()["c"]
        recent = con.execute("SELECT * FROM tasks WHERE type!='scan' ORDER BY id DESC LIMIT 5").fetchall()
    finally:
        con.close()
    usage = shutil.disk_usage(config.DATA_DIR)
    device = None
    try:
        cached = db.get_meta("device_info")
        device = json.loads(cached) if cached else None
    except Exception:
        device = None
    acc = cfg.get("account") or {}
    dev_sn = (cfg.get("device_sn") or "").strip() or ((device or {}).get("deviceName") or "")
    return {
        "device": device,
        "device_sn": dev_sn,
        "account_configured": bool((acc.get("user") and acc.get("pass_md5")) or os.environ.get("SM_TOKEN")),
        "service_enabled": bool((cfg.get("service") or {}).get("enabled", True)),
        "counts": counts,
        "total_recordings": total["c"], "total_size": total["s"],
        "disk": {"total": usage.total, "used": usage.used, "free": usage.free},
        "running_task": db.row_to_dict(running),
        "queued_tasks": queued,
        "recent_tasks": [db.row_to_dict(x) for x in recent],
        "config": {
            "service": {"enabled": bool((cfg.get("service") or {}).get("enabled", True))},
            "events": cfg["events"], "retention": cfg["retention"], "preview": cfg["preview"],
            "retry": cfg["retry"], "speed": cfg["speed"],
            "device_sn": cfg["device_sn"], "product_key": cfg["product_key"],
            "dirs": cfg["dirs"],
        },
        "last_event_scan": db.get_meta("last_event_scan"),
        "last_retention": _last_retention(),
        "reconcile": reconcile.get_reconcile(),
        "scan_status": _scan_status(cfg),
        "server_time": config.now_local().isoformat(timespec="seconds"),
    }


def _last_retention():
    raw = db.get_meta("last_retention")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def _scan_status(cfg):
    ev = cfg.get("events") or {}
    svc_on = bool((cfg.get("service") or {}).get("enabled", True))
    ev_on = bool(ev.get("enabled", True))
    interval = max(1, int(ev.get("interval_min", 5)))
    acc = cfg.get("account") or {}
    has_creds = bool((acc.get("user") or "").strip() and (acc.get("pass_md5") or "").strip())
    enabled = svc_on and ev_on and has_creds
    last_scan = db.get_meta("last_event_scan")
    try:
        state = json.loads(db.get_meta("scan_state") or "{}")
    except Exception:
        state = {}
    con = db.connect()
    try:
        running = con.execute(
            "SELECT id, status, message, created_at, started_at FROM tasks WHERE type='scan' AND status IN ('queued','running') ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        con.close()
    last_ts = int(float(last_scan)) if last_scan else None
    next_ts = None
    if enabled and last_ts:
        next_ts = int(last_ts + interval * 60)
    return {
        "enabled": enabled,
        "service_enabled": svc_on,
        "events_enabled": ev_on,
        "has_credentials": has_creds,
        "interval_min": interval,
        "last_time": last_ts,
        "last_ok": state.get("ok"),
        "last_message": state.get("message") or "",
        "last_error": state.get("error") or "",
        "last_dates": state.get("dates") or [],
        "last_new": state.get("new"),
        "running": bool(running),
        "running_status": running["status"] if running else "",
        "running_message": running["message"] if running else "",
        "next_time": next_ts,
    }


@app.get("/api/scan/status")
def scan_status():
    return _scan_status(config.load_config())


class TestDeviceReq(BaseModel):
    account_user: str | None = None
    account_password: str | None = None
    device_sn: str | None = None


@app.post("/api/test-device")
def test_device(req: TestDeviceReq | None = None):
    cfg = config.load_config()
    sn = (req.device_sn or cfg.get("device_sn") or "").strip() if req else cfg.get("device_sn")
    try:
        # 设置页传入当前输入的账号密码时，直接用它测试（无需先保存）
        if req and (req.account_user or req.account_password):
            acc = cfg.get("account") or {}
            user = (req.account_user or acc.get("user") or "").strip()
            pw = (hashlib.md5(req.account_password.encode()).hexdigest()
                  if req.account_password else (acc.get("pass_md5") or ""))
            dev = test_device_with_credentials(user, pw, sn)
        else:
            dev = events.find_device(cfg)
        keep = {k: dev.get(k) for k in ("id", "deviceName", "devModel", "productKey", "firmwareVersion", "status", "deviceSource", "deviceNickname")}
        db.set_meta("device_info", json.dumps(keep, ensure_ascii=False))
        # 首次使用未填写 SN/ProductKey 时，自动回填到配置
        cfg2 = config.load_config()
        changed = False
        if not (cfg2.get("device_sn") or "").strip() and keep.get("deviceName"):
            cfg2["device_sn"] = keep["deviceName"]
            changed = True
        if not (cfg2.get("product_key") or "").strip() and keep.get("productKey"):
            cfg2["product_key"] = keep["productKey"]
            changed = True
        if changed:
            config.save_config(cfg2)
            config.ensure_dirs(cfg2)
        return {"ok": True, "device": keep}
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)[:300]}, status_code=200)


# ---------------- tasks ----------------
@app.get("/api/tasks")
def list_tasks(limit: int = 100, offset: int = 0, type: str = None, status: str = None,
               range: str = None, q: str = None):
    conds, args = ["type!='scan'"], []
    if type and type != "all":
        conds.append("type=?")
        args.append(type)
    if status and status != "all":
        conds.append("status=?")
        args.append(status)
    days = {"today": 1, "1d": 1, "3d": 3, "7d": 7, "30d": 30}.get(range or "")
    if days:
        day0 = config.now_local().replace(hour=0, minute=0, second=0, microsecond=0)
        cutoff = int((day0 - datetime.timedelta(days=days - 1)).timestamp())
        conds.append("created_at>=?")
        args.append(cutoff)
    if q:
        conds.append("(title LIKE ? OR message LIKE ?)")
        args += [f"%{q}%", f"%{q}%"]
    where = "WHERE " + " AND ".join(conds)
    con = db.connect()
    try:
        total = con.execute(f"SELECT COUNT(*) c FROM tasks {where}", args).fetchone()["c"]
        rows = con.execute(f"SELECT * FROM tasks {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                           args + [limit, offset]).fetchall()
        return {"items": [db.row_to_dict(r) for r in rows], "total": total}
    finally:
        con.close()


@app.post("/api/tasks/{tid}/retry")
def retry_task(tid: int):
    t = worker.get_task(tid)
    if not t:
        raise HTTPException(404, "task not found")
    if t["type"] not in ("event", "range", "preview"):
        raise HTTPException(400, "该类型任务不支持重试")
    if t["status"] != "failed":
        raise HTTPException(400, "只有失败的任务可以重试")
    if isinstance(t.get("result"), dict) and t["result"].get("auto_retried"):
        raise HTTPException(400, "该任务已自动重排重试，请查看新任务")
    params = t.get("params") or {}
    if isinstance(params, str):
        try:
            params = json.loads(params)
        except Exception:
            params = {}
    params = dict(params)
    params["auto"] = False
    title = str(t["title"]).replace("（部分）", "")
    nid = worker.enqueue_task(t["type"], title, params)
    return {"ok": True, "task_id": nid}


@app.get("/api/tasks/{tid}")
def task_detail(tid: int):
    t = worker.get_task(tid)
    if not t:
        raise HTTPException(404, "task not found")
    return t


@app.post("/api/tasks/{tid}/cancel")
def cancel_task(tid: int):
    t = worker.get_task(tid)
    if not t:
        raise HTTPException(404, "task not found")
    if t["status"] == "queued":
        worker.update_task(tid, status="cancelled", finished_at=int(time.time()), message="已取消")
        return {"ok": True}
    if t["status"] == "running":
        worker.update_task(tid, status="cancelled", message="正在取消…")
        return {"ok": True}
    return {"ok": False, "message": f"任务状态为 {t['status']}，无法取消"}


@app.post("/api/tasks/clear-finished")
def clear_finished():
    con = db.connect()
    try:
        con.execute("DELETE FROM tasks WHERE status IN ('done','failed','cancelled') AND id NOT IN (SELECT task_id FROM recordings WHERE task_id IS NOT NULL)")
        con.commit()
        return {"ok": True}
    finally:
        con.close()


# ---------------- scan / export ----------------
class ScanReq(BaseModel):
    dates: list[str] | None = None


@app.post("/api/scan")
def manual_scan(req: ScanReq | None = None):
    cfg = config.load_config()
    dates = (req.dates if req and req.dates else None)
    if not dates:
        days = max(1, int(cfg["events"].get("lookback_days", 2)))
        dates = [(config.now_local().date() - datetime.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)][::-1]
    for d in dates:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            raise HTTPException(400, f"日期格式错误: {d}")
    tid = worker.enqueue_task("scan", f"扫描事件 {'/'.join(dates)}", {"dates": dates, "auto": False})
    return {"ok": True, "task_id": tid}


class RangeReq(BaseModel):
    date: str
    start_time: str = "00:00"
    end_time: str = "24:00"


@app.post("/api/export/range")
def export_range(req: RangeReq):
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", req.date):
        raise HTTPException(400, "日期格式应为 YYYY-MM-DD")
    try:
        start = _parse_local(req.date, req.start_time)
        stop = _parse_local(req.date, req.end_time)
    except Exception as e:
        raise HTTPException(400, f"时间解析失败: {e}")
    if stop <= start:
        raise HTTPException(400, "结束时间必须晚于开始时间")
    if stop - start > 7 * 86400:
        raise HTTPException(400, "单次导出时间范围不能超过 7 天")
    st = config.ts_to_local(start).strftime("%H:%M")
    en = config.ts_to_local(stop).strftime("%H:%M")
    title = f"手动导出 {req.date} {st}-{en}"
    tid = worker.enqueue_task("range", title, {
        "kind": "range", "date": req.date, "start": start, "stop": stop, "auto": False,
        "labels": "手动导出"})
    return {"ok": True, "task_id": tid, "start": start, "stop": stop}


# ---------------- recordings ----------------
@app.get("/api/recordings")
def list_recordings(kind: str = "all", date: str = None, date_from: str = None, date_to: str = None,
                    q: str = None, labels: str = None, locked: int = 0, page: int = 1, page_size: int = 20,
                    limit: int = None, offset: int = 0):
    conds, args = [], []
    if kind == "event":
        conds.append("kind='event'")
    elif kind in ("range", "recording"):
        conds.append("kind='range'")
    if int(locked or 0) == 1:
        conds.append("COALESCE(locked, 0)=1")
    if date:
        conds.append("date=?")
        args.append(date)
    if date_from:
        conds.append("date>=?")
        args.append(date_from)
    if date_to:
        conds.append("date<=?")
        args.append(date_to)
    label_list = [x.strip() for x in (labels or "").split(",") if x.strip()]
    if label_list:
        conds.append("(" + " OR ".join("title LIKE ?" for _ in label_list) + ")")
        args += [f"%{x}%" for x in label_list]
    if q:
        conds.append("(title LIKE ? OR date LIKE ?)")
        args += [f"%{q}%", f"%{q}%"]
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    con = db.connect()
    try:
        total = con.execute(f"SELECT COUNT(*) c FROM recordings {where}", args).fetchone()["c"]
        if limit is not None:
            lim, off = max(1, min(1000, int(limit))), max(0, int(offset))
        else:
            lim = max(1, min(100, int(page_size or 20)))
            off = max(0, (max(1, int(page or 1)) - 1) * lim)
        rows = con.execute(f"SELECT * FROM recordings {where} ORDER BY start_ts DESC, id DESC LIMIT ? OFFSET ?",
                           args + [lim, off]).fetchall()
        items = [_recording_dict(r) for r in rows]
        label_options = set()
        for r in con.execute("SELECT DISTINCT title FROM recordings WHERE kind='event'").fetchall():
            for x in _parse_title_labels(r["title"], "event"):
                label_options.add(x)
        dates = [r["date"] for r in con.execute("SELECT DISTINCT date FROM recordings ORDER BY date DESC LIMIT 60").fetchall()]
        return {"items": items, "total": total, "page": (off // lim) + 1,
                "page_size": lim, "label_options": sorted(label_options), "dates": dates}
    finally:
        con.close()


@app.get("/api/recordings/{rid}")
def recording_detail(rid: int):
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
    finally:
        con.close()
    if not r:
        raise HTTPException(404, "录像不存在")
    return _recording_dict(r)


@app.delete("/api/recordings/{rid}")
def delete_recording(rid: int):
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
        if not r:
            raise HTTPException(404, "录像不存在")
        path = r["path"]
        try:
            if path and os.path.exists(path):
                os.remove(path)
        except Exception as e:
            raise HTTPException(500, f"删除文件失败: {e}")
        if r["thumb"]:
            try:
                os.remove(os.path.join(config.dir_thumbs(), r["thumb"]))
            except OSError:
                pass
        if r["preview"]:
            try:
                os.remove(os.path.join(config.dir_previews(), r["preview"]))
            except OSError:
                pass
        con.execute("UPDATE event_windows SET recording_id=NULL WHERE recording_id=?", (rid,))
        con.execute("DELETE FROM recordings WHERE id=?", (rid,))
        con.commit()
        return {"ok": True}
    finally:
        con.close()


class PreviewReq(BaseModel):
    regenerate: bool = False


@app.post("/api/recordings/{rid}/preview")
def request_preview(rid: int, req: PreviewReq | None = None):
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
    finally:
        con.close()
    if not r:
        raise HTTPException(404, "录像不存在")
    if req and req.regenerate and r["preview"]:
        p = os.path.join(config.dir_previews(), r["preview"])
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass
        con = db.connect()
        try:
            con.execute("UPDATE recordings SET preview='' WHERE id=?", (rid,))
            con.commit()
        finally:
            con.close()
        r = dict(r)
        r["preview"] = ""
    elif r["preview"] and os.path.exists(os.path.join(config.dir_previews(), r["preview"])):
        return {"ok": True, "ready": True, "preview_url": f"/api/recordings/{rid}/preview-stream"}
    # avoid duplicate queued preview tasks
    con = db.connect()
    try:
        rows = con.execute("SELECT id FROM tasks WHERE type='preview' AND status IN ('queued','running')").fetchall()
        for row in rows:
            t = worker.get_task(row["id"])
            if isinstance(t.get("params"), dict) and int(t["params"].get("recording_id", 0)) == rid:
                return {"ok": True, "ready": False, "task_id": row["id"]}
    finally:
        con.close()
    tid = worker.enqueue_task("preview", f"转码预览: {r['title']}", {"recording_id": rid})
    return {"ok": True, "ready": False, "task_id": tid}


@app.delete("/api/recordings/{rid}/preview")
def delete_preview(rid: int):
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
        if not r:
            raise HTTPException(404, "录像不存在")
        if not r["preview"]:
            return {"ok": True, "removed": False}
        rows = con.execute("SELECT id FROM tasks WHERE type='preview' AND status IN ('queued','running')").fetchall()
        for row in rows:
            t = worker.get_task(row["id"])
            if isinstance(t.get("params"), dict) and int(t["params"].get("recording_id", 0)) == rid:
                raise HTTPException(400, "该录像的预览正在转码，请等待完成或先取消任务")
        p = os.path.join(config.dir_previews(), r["preview"])
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError as e:
            raise HTTPException(500, f"删除预览失败: {e}")
        con.execute("UPDATE recordings SET preview='' WHERE id=?", (rid,))
        con.commit()
        return {"ok": True, "removed": True}
    finally:
        con.close()


# ---------------- streaming with Range ----------------
def _serve_file(path, request: Request, content_type="video/mp4", download_name=None, inline=True):
    if not os.path.exists(path):
        raise HTTPException(404, "文件不存在")
    size = os.path.getsize(path)
    start, end = 0, size - 1
    status = 200
    rng = request.headers.get("range")
    if rng:
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        if m:
            if m.group(1):
                start = int(m.group(1))
            if m.group(2):
                end = min(int(m.group(2)), size - 1)
            if not m.group(1) and m.group(2):
                start = max(0, size - int(m.group(2)))
                end = size - 1
            if start > end or start >= size:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            status = 206
    length = end - start + 1
    chunk = 1024 * 512

    def gen():
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                data = f.read(min(chunk, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Content-Type": content_type,
        "Cache-Control": "no-cache",
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    if download_name:
        from urllib.parse import quote
        disp = "attachment" if not inline else "inline"
        headers["Content-Disposition"] = f"{disp}; filename*=UTF-8''{quote(download_name)}"
    return StreamingResponse(gen(), status_code=status, headers=headers, media_type=content_type)


@app.api_route("/api/recordings/{rid}/stream", methods=["GET", "HEAD"])
def stream_recording(rid: int, request: Request):
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
    finally:
        con.close()
    if not r:
        raise HTTPException(404, "录像不存在")
    return _serve_file(r["path"], request, "video/mp4")


@app.get("/api/recordings/{rid}/download")
def download_recording(rid: int, request: Request):
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
    finally:
        con.close()
    if not r:
        raise HTTPException(404, "录像不存在")
    return _serve_file(r["path"], request, "video/mp4", download_name=os.path.basename(r["path"]), inline=False)


@app.get("/api/recordings/{rid}/preview-stream")
def preview_stream(rid: int, request: Request):
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
    finally:
        con.close()
    if not r or not r["preview"]:
        raise HTTPException(404, "预览尚未生成")
    p = os.path.join(config.dir_previews(), r["preview"])
    return _serve_file(p, request, "video/mp4")


@app.get("/api/recordings/{rid}/thumb")
def thumb_recording(rid: int):
    con = db.connect()
    try:
        r = con.execute("SELECT thumb FROM recordings WHERE id=?", (rid,)).fetchone()
    finally:
        con.close()
    if not r or not r["thumb"]:
        raise HTTPException(404, "无缩略图")
    p = os.path.join(config.dir_thumbs(), r["thumb"])
    if not os.path.exists(p):
        raise HTTPException(404, "无缩略图")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


# ---------------- events metadata / timeline ----------------
def _effective_sn(cfg):
    sn = (cfg.get("device_sn") or "").strip()
    if sn:
        return sn
    try:
        return worker.get_worker()._effective_device(cfg)[0] or "device"
    except Exception:
        return "device"


@app.get("/api/events")
def day_events(date: str):
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        raise HTTPException(400, "日期格式错误")
    cfg = config.load_config()
    p = os.path.join(config.dir_events(cfg), _effective_sn(cfg), date, "events.json")
    if not os.path.exists(p):
        return {"date": date, "items": []}
    try:
        rows = json.load(open(p, encoding="utf-8"))
    except Exception:
        rows = []
    out = []
    for r in rows:
        out.append({
            "eventId": r.get("eventId"), "alarmName": r.get("alarmLabel") or r.get("alarmName"),
            "eventTime": r.get("eventTime"), "clipStart": r.get("clipStart"), "clipStop": r.get("clipStop"),
            "snapshot": (f"/api/events/snapshot?date={date}&name={r.get('snapshot', '').split('/')[-1]}"
                         if r.get("snapshot") else None),
            "clip": r.get("clip"),
        })
    return {"date": date, "items": out}


@app.get("/api/events/snapshot")
def event_snapshot(date: str, name: str):
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date) or "/" in name or "\\" in name or ".." in name:
        raise HTTPException(400, "参数错误")
    cfg = config.load_config()
    p = os.path.join(config.dir_events(cfg), _effective_sn(cfg), date, "snapshots", name)
    if not os.path.exists(p):
        raise HTTPException(404, "图片不存在")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/events/days")
def event_days():
    """返回有事件记录的日期与数量，供日历快速定位。"""
    cfg = config.load_config()
    root = os.path.join(config.dir_events(cfg), _effective_sn(cfg))
    out = []
    if os.path.isdir(root):
        for d in sorted(os.listdir(root), reverse=True):
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
                continue
            p = os.path.join(root, d, "events.json")
            if not os.path.isfile(p):
                continue
            try:
                rows = json.load(open(p, encoding="utf-8"))
                out.append({"date": d, "count": len(rows) if isinstance(rows, list) else 0})
            except Exception:
                pass
    return {"days": out[:120]}


@app.get("/api/timeline")
def timeline(date: str):
    """按天合并事件抓拍与录像记录，返回可点击播放的时间轴条目。"""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        raise HTTPException(400, "日期格式错误")
    ev_items = day_events(date)["items"]
    s, e = events.day_bounds_ts(date)
    con = db.connect()
    try:
        recs = con.execute(
            "SELECT * FROM recordings WHERE start_ts>=? AND start_ts<? ORDER BY start_ts ASC, id ASC",
            (s, e)).fetchall()
    finally:
        con.close()
    rec_dicts = [_recording_dict(r) for r in recs]
    by_path = {os.path.basename(r["path"]): r["id"] for r in rec_dicts if r.get("path")}
    items = []
    for ev in ev_items:
        rid = None
        clip = os.path.basename(ev.get("clip") or "")
        if clip and clip in by_path:
            rid = by_path[clip]
        else:
            st = ev.get("clipStart")
            en = ev.get("clipStop")
            if st is not None and en is not None:
                for r in rec_dicts:
                    if r["kind"] == "event" and r["start_ts"] and r["end_ts"]:
                        if not (r["end_ts"] < st - 2 or r["start_ts"] > en + 2):
                            rid = r["id"]
                            break
        items.append({
            "type": "event", "time": ev.get("clipStart") or ev.get("eventTime"),
            "start_ts": ev.get("clipStart"), "end_ts": ev.get("clipStop"),
            "label": ev.get("alarmName") or "事件", "snapshot": ev.get("snapshot"),
            "recording_id": rid,
        })
    linked = set(x["recording_id"] for x in items if x.get("recording_id"))
    for r in rec_dicts:
        if r["kind"] == "range" or r["id"] not in linked:
            items.append({
                "type": "range" if r["kind"] == "range" else "event",
                "time": r["start_ts"], "start_ts": r["start_ts"], "end_ts": r["end_ts"],
                "label": "手动时段" if r["kind"] == "range" else "事件片段",
                "snapshot": r.get("thumb_url"), "recording_id": r["id"],
                "title": r.get("title"),
            })
    items.sort(key=lambda x: (x.get("time") or 0, x.get("recording_id") or 0))
    return {"date": date, "items": items}


# ---------------- recording meta (lock/note) ----------------
class RecMetaReq(BaseModel):
    locked: bool | None = None
    note: str | None = None


@app.put("/api/recordings/{rid}/meta")
def put_recording_meta(rid: int, req: RecMetaReq):
    con = db.connect()
    try:
        r = con.execute("SELECT id FROM recordings WHERE id=?", (rid,)).fetchone()
        if not r:
            raise HTTPException(404, "录像不存在")
        sets, args = [], []
        if req.locked is not None:
            sets.append("locked=?")
            args.append(1 if req.locked else 0)
        if req.note is not None:
            sets.append("note=?")
            args.append(str(req.note)[:500])
        if sets:
            con.execute("UPDATE recordings SET " + ", ".join(sets) + " WHERE id=?", args + [rid])
            con.commit()
    finally:
        con.close()
    return {"ok": True, "locked": bool(req.locked) if req.locked is not None else None}


# ---------------- startup reconciliation ----------------
@app.get("/api/reconcile")
def get_reconcile():
    return reconcile.get_reconcile()


@app.post("/api/reconcile/clean-orphans")
def clean_reconcile_orphans():
    return reconcile.clean_orphans()


@app.post("/api/reconcile/remove-missing")
def remove_reconcile_missing():
    return reconcile.remove_missing()


# ---------------- read-only share links ----------------
class ShareReq(BaseModel):
    scope: str = "recording"       # recording | library
    rid: int | None = None
    days: int = 7                  # 0 = 永久有效
    code: str = ""                 # 查看码（留空表示不需要）
    date_from: str | None = None
    date_to: str | None = None
    kind: str | None = None
    labels: str | None = None
    locked: int | None = None


def _share_cfg():
    return config.load_config()


def _check_share(request: Request, rid=None):
    tok_str = request.query_params.get("share") or request.headers.get("X-Share-Token") or ""
    tok = share.parse_token(_share_cfg(), tok_str)
    if not tok:
        raise HTTPException(401, "分享链接无效或已过期")
    need = str(tok.get("code") or "").strip()
    if need:
        given = (request.query_params.get("code") or request.headers.get("X-Share-Code") or "").strip()
        if not given:
            raise HTTPException(403, "需要输入查看码")
        if not hmac.compare_digest(given, need):
            raise HTTPException(403, "查看码不正确")
    if rid is not None and not share.allows_recording(tok, rid):
        raise HTTPException(403, "该分享链接不包含此录像")
    return tok


@app.get("/api/share/meta")
def share_meta(request: Request):
    tok_str = request.query_params.get("share") or ""
    tok = share.parse_token(_share_cfg(), tok_str)
    if not tok:
        raise HTTPException(401, "分享链接无效或已过期")
    return {"ok": True, "code_required": bool(str(tok.get("code") or "").strip()),
            "expires": tok.get("exp"), "permanent": int(tok.get("exp") or 0) <= 0,
            "scope": tok.get("scope")}


class ShareVerifyReq(BaseModel):
    share: str = ""
    code: str = ""


@app.post("/api/share/verify")
def share_verify(req: ShareVerifyReq):
    tok = share.parse_token(_share_cfg(), req.share or "")
    if not tok:
        raise HTTPException(401, "分享链接无效或已过期")
    need = str(tok.get("code") or "").strip()
    if need:
        given = (req.code or "").strip()
        if not given:
            raise HTTPException(400, "请输入查看码")
        if not hmac.compare_digest(given, need):
            raise HTTPException(403, "查看码不正确")
    return {"ok": True, "expires": tok.get("exp"), "permanent": int(tok.get("exp") or 0) <= 0}


@app.get("/share/{token}", response_class=HTMLResponse)
def share_page(token: str):
    cfg = _share_cfg()
    if not share.parse_token(cfg, token):
        return HTMLResponse("<h2>分享链接无效或已过期</h2>", status_code=404)
    p = os.path.join(STATIC_DIR, "index.html")
    return FileResponse(p, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@app.post("/api/share/create")
def create_share(request: Request, req: ShareReq):
    cfg = _share_cfg()
    raw_days = int(req.days if req.days is not None else 7)
    days = 0 if raw_days <= 0 else max(1, min(365, raw_days))
    exp = 0 if days == 0 else int(time.time()) + days * 86400
    code = re.sub(r"[^A-Za-z0-9]", "", (req.code or ""))[:8]
    payload = {"scope": req.scope, "exp": exp}
    if req.scope == "recording":
        if not req.rid:
            raise HTTPException(400, "缺少录像 ID")
        con = db.connect()
        try:
            r = con.execute("SELECT id FROM recordings WHERE id=?", (req.rid,)).fetchone()
        finally:
            con.close()
        if not r:
            raise HTTPException(404, "录像不存在")
        payload["rid"] = int(req.rid)
    else:
        if req.date_from:
            payload["date_from"] = req.date_from
        if req.date_to:
            payload["date_to"] = req.date_to
        if req.kind:
            payload["kind"] = req.kind
        if req.labels:
            payload["labels"] = req.labels
        conds, args = [], []
        if req.date_from:
            conds.append("date>=?")
            args.append(req.date_from)
        if req.date_to:
            conds.append("date<=?")
            args.append(req.date_to)
        if req.kind in ("event", "range"):
            conds.append("kind=?")
            args.append(req.kind)
        if req.locked:
            conds.append("COALESCE(locked,0)=1")
        label_list = [x.strip() for x in (req.labels or "").split(",") if x.strip()]
        if label_list:
            conds.append("(" + " OR ".join("title LIKE ?" for _ in label_list) + ")")
            args += [f"%{x}%" for x in label_list]
        where = ("WHERE " + " AND ".join(conds)) if conds else ""
        con = db.connect()
        try:
            rows = con.execute(
                f"SELECT id FROM recordings {where} ORDER BY start_ts DESC, id DESC LIMIT 500", args).fetchall()
            payload["rids"] = [r["id"] for r in rows]
        finally:
            con.close()
    lid, token = share.create_link(cfg, payload, exp, code=code)
    base = str(request.base_url).rstrip("/")
    logs.add(f"share link #{lid} created: scope={req.scope} days={days or 'permanent'} code={'yes' if code else 'no'}",
             source="share")
    return {"ok": True, "id": lid, "token": token, "url": base + "/share/" + token,
            "expires": exp, "days": days, "permanent": days == 0, "code": code}


@app.get("/api/share/links")
def list_share_links(request: Request):
    base = str(request.base_url).rstrip("/")
    items = share.list_links()
    con = db.connect()
    try:
        for it in items:
            row = con.execute("SELECT token FROM share_links WHERE id=?", (it["id"],)).fetchone()
            it["url"] = (base + "/share/" + row["token"]) if row else ""
    finally:
        con.close()
    return {"items": items, "server_time": int(time.time())}


class ShareUpdateReq(BaseModel):
    days: int | None = None          # 从现在起重新设置有效天数
    expires_at: int | None = None    # 或直接指定过期时间戳
    revoked: bool | None = None
    note: str | None = None


@app.put("/api/share/links/{lid}")
def update_share_link(lid: int, req: ShareUpdateReq):
    link = share.get_link_with_token(lid)
    if not link:
        raise HTTPException(404, "分享链接不存在")
    exp = None
    now = int(time.time())
    if req.days is not None:
        d = int(req.days)
        exp = 0 if d <= 0 else now + max(1, min(365, d)) * 86400
    elif req.expires_at is not None:
        if int(req.expires_at) <= now:
            raise HTTPException(400, "新的有效期必须晚于当前时间")
        exp = int(req.expires_at)
    ok = share.update_link(lid, expires_at=exp, revoked=req.revoked, note=req.note)
    if not ok:
        raise HTTPException(404, "分享链接不存在")
    logs.add(f"share link #{lid} updated: expires_at={exp} revoked={req.revoked}", source="share")
    updated = share.get_link_with_token(lid)
    updated.pop("token", None)
    return {"ok": True, "item": updated}


@app.delete("/api/share/links/{lid}")
def delete_share_link(lid: int):
    if not share.delete_link(lid):
        raise HTTPException(404, "分享链接不存在")
    logs.add(f"share link #{lid} deleted", source="share")
    return {"ok": True}


@app.post("/api/share/delete-all")
def delete_all_shares():
    n = share.delete_all()
    logs.add(f"all share links deleted ({n} records)", source="share")
    return {"ok": True, "deleted": n}


@app.post("/api/share/revoke")
def revoke_shares():
    cfg = _share_cfg()
    auth = cfg.setdefault("auth", {})
    try:
        auth["share_epoch"] = int(auth.get("share_epoch") or 0) + 1
    except Exception:
        auth["share_epoch"] = 1
    # 兼容旧版无 jti 的令牌：epoch 变化后全部失效；同时把新链接表全部标记取消
    config.save_config(cfg)
    n = share.revoke_all()
    logs.add(f"all share links revoked ({n} records, epoch={auth['share_epoch']})", source="share")
    return {"ok": True, "revoked": n}


@app.get("/api/share/data")
def share_data(request: Request):
    tok = _check_share(request)
    share.touch_visit(tok.get("jti")) if tok.get("jti") else None
    allowed = tok.get("rids")
    if tok.get("scope") == "recording":
        allowed = [int(tok["rid"])]
    conds, args = [], []
    if allowed is not None:
        if not allowed:
            return {"scope": tok["scope"], "expires": tok["exp"],
                    "permanent": int(tok.get("exp") or 0) <= 0,
                    "code_required": bool(str(tok.get("code") or "").strip()), "items": []}
        conds.append("id IN (" + ",".join("?" for _ in allowed) + ")")
        args += [int(x) for x in allowed]
    if tok.get("date_from"):
        conds.append("date>=?")
        args.append(tok["date_from"])
    if tok.get("date_to"):
        conds.append("date<=?")
        args.append(tok["date_to"])
    if tok.get("kind") in ("event", "range"):
        conds.append("kind=?")
        args.append(tok["kind"])
    label_list = [x.strip() for x in (tok.get("labels") or "").split(",") if x.strip()]
    if label_list:
        conds.append("(" + " OR ".join("title LIKE ?" for _ in label_list) + ")")
        args += [f"%{x}%" for x in label_list]
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    con = db.connect()
    try:
        rows = con.execute(f"SELECT * FROM recordings {where} ORDER BY start_ts DESC, id DESC LIMIT 200", args).fetchall()
    finally:
        con.close()
    items = []
    q = "?share=" + request.query_params.get("share", "")
    if str(tok.get("code") or "").strip():
        q += "&code=" + request.query_params.get("code", "")
    for r in rows:
        d = _recording_dict(r)
        d["share_stream_url"] = d["stream_url"] + q
        d["share_preview_url"] = d["preview_url"] + q
        d["share_download_url"] = d["download_url"] + q
        d["share_thumb_url"] = (d["thumb_url"] + q) if d.get("thumb_url") else None
        items.append(d)
    return {"scope": tok["scope"], "expires": tok["exp"],
            "permanent": int(tok.get("exp") or 0) <= 0,
            "code_required": bool(str(tok.get("code") or "").strip()), "items": items}


def _share_file(request: Request, rid: int, field: str):
    tok = _check_share(request, rid)
    if tok.get("jti") and field == "download":
        share.touch_visit(tok.get("jti"), count=True)
    elif tok.get("jti"):
        share.touch_visit(tok.get("jti"), count=False)
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
    finally:
        con.close()
    if not r:
        raise HTTPException(404, "录像不存在")
    if field == "stream":
        return _serve_file(r["path"], request, "video/mp4")
    if field == "preview":
        name = r["preview"]
        if not name:
            raise HTTPException(404, "无预览")
        return _serve_file(os.path.join(config.dir_previews(), name), request, "video/mp4")
    if field == "download":
        if not r["path"] or not os.path.exists(r["path"]):
            raise HTTPException(404, "文件不存在")
        return _serve_file(r["path"], request, "video/mp4",
                           download_name=os.path.basename(r["path"]), inline=False)
    if field == "thumb":
        if not r["thumb"]:
            raise HTTPException(404, "无缩略图")
        p = os.path.join(config.dir_thumbs(), os.path.basename(r["thumb"]))
        if not os.path.exists(p):
            raise HTTPException(404, "无缩略图")
        return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})
    raise HTTPException(400, "参数错误")


@app.api_route("/api/share/stream/{rid}", methods=["GET", "HEAD"])
def share_stream(request: Request, rid: int):
    return _share_file(request, rid, "stream")


@app.api_route("/api/share/preview-stream/{rid}", methods=["GET", "HEAD"])
def share_preview_stream(request: Request, rid: int):
    return _share_file(request, rid, "preview")


@app.get("/api/share/download/{rid}")
def share_download(request: Request, rid: int):
    return _share_file(request, rid, "download")


@app.get("/api/share/thumb/{rid}")
def share_thumb(request: Request, rid: int):
    return _share_file(request, rid, "thumb")


# ---------------- auth & push ----------------
class LoginReq(BaseModel):
    password: str = ""


@app.get("/api/auth/status")
def auth_status(request: Request):
    cfg = config.load_config()
    required = bool((cfg.get("auth") or {}).get("password_hash"))
    got = request.cookies.get("sm_session") or ""
    expected = config.session_token(cfg)
    authed = (not required) or bool(expected and hmac.compare_digest(got, expected))
    return {"required": required, "authed": bool(authed)}


def _set_session_cookie(response: Response, cfg):
    response.set_cookie("sm_session", config.session_token(cfg), httponly=True, samesite="lax",
                        max_age=30 * 86400, path="/")


_LOGIN_ATTEMPTS = {}
_LOGIN_LOCK_GUARD = threading.Lock()
LOGIN_MAX_FAILS = 5
LOGIN_LOCK_SECONDS = 1800


def _client_key(request: Request):
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    ip = fwd or (request.client.host if request.client else "-")
    ua = (request.headers.get("user-agent") or "")[:120]
    return ip + "|" + hashlib.sha1(ua.encode("utf-8", "ignore")).hexdigest()[:12]


@app.post("/api/auth/login")
def auth_login(req: LoginReq, response: Response, request: Request):
    cfg = config.load_config()
    if not (cfg.get("auth") or {}).get("password_hash"):
        return {"ok": True}
    now = time.time()
    key = _client_key(request)
    with _LOGIN_LOCK_GUARD:
        rec = _LOGIN_ATTEMPTS.get(key) or {"fails": [], "locked_until": 0.0}
        if rec["locked_until"] and rec["locked_until"] > now:
            remain = int(rec["locked_until"] - now)
            raise HTTPException(429, f"连续登录失败次数过多，请 {max(1, (remain + 59) // 60)} 分钟后再试")
        if rec["locked_until"] and rec["locked_until"] <= now:
            rec = {"fails": [], "locked_until": 0.0}
        if not config.verify_auth_password(cfg, req.password or ""):
            rec["fails"] = [t for t in rec["fails"] if now - t < LOGIN_LOCK_SECONDS] + [now]
            if len(rec["fails"]) >= LOGIN_MAX_FAILS:
                rec = {"fails": [], "locked_until": now + LOGIN_LOCK_SECONDS}
                _LOGIN_ATTEMPTS[key] = rec
                logs.add(f"login locked for {LOGIN_LOCK_SECONDS // 60} min after {LOGIN_MAX_FAILS} failures: {key}",
                         level="WARN", source="auth")
                raise HTTPException(429, f"连续登录失败 {LOGIN_MAX_FAILS} 次，已禁止当前设备 30 分钟内再次登录")
            _LOGIN_ATTEMPTS[key] = rec
            left = LOGIN_MAX_FAILS - len(rec["fails"])
            logs.add(f"login failed ({len(rec['fails'])}/{LOGIN_MAX_FAILS}) from {key}", level="WARN", source="auth")
            raise HTTPException(401, f"平台密码不正确（还可尝试 {left} 次）")
        _LOGIN_ATTEMPTS.pop(key, None)
        if len(_LOGIN_ATTEMPTS) > 500:
            for k in [k for k, v in _LOGIN_ATTEMPTS.items()
                      if v["locked_until"] < now and (not v["fails"] or now - v["fails"][-1] > LOGIN_LOCK_SECONDS)]:
                _LOGIN_ATTEMPTS.pop(k, None)
    _set_session_cookie(response, cfg)
    return {"ok": True}


@app.post("/api/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie("sm_session", path="/")
    return {"ok": True}


class PasswordReq(BaseModel):
    current_password: str | None = None
    new_password: str


@app.post("/api/auth/password")
def change_auth_password(req: PasswordReq, response: Response):
    cfg = config.load_config()
    auth = cfg.get("auth") or {}
    if auth.get("password_hash") and not config.verify_auth_password(cfg, req.current_password or ""):
        raise HTTPException(400, "当前密码不正确")
    new = (req.new_password or "").strip()
    if len(new) < 4:
        raise HTTPException(400, "新密码至少 4 位")
    config.set_auth_password(cfg, new)
    config.save_config(cfg)
    _set_session_cookie(response, cfg)
    return {"ok": True}


@app.post("/api/push/test")
def push_test():
    cfg = config.load_config()
    if not (cfg.get("push") or {}).get("token"):
        raise HTTPException(400, "请先填写 PushPlus Token 并保存")
    ok, msg = notify.send_test(cfg)
    return {"ok": ok, "message": msg}


# ---------------- logs & diagnostics ----------------
@app.get("/api/logs")
def api_logs(lines: int = 200):
    return {"lines": logs.recent(lines)}


@app.get("/api/diagnostics")
def api_diagnostics():
    data = logs.build_diagnostics(APP_VERSION, APP_START)
    return Response(content=data, media_type="application/zip", headers={
        "Content-Disposition": 'attachment; filename="shenmou-diagnostics.zip"',
        "Cache-Control": "no-store",
    })


# ---------------- settings ----------------
@app.get("/api/config")
def get_config():
    cfg = config.load_config()
    out = json.loads(json.dumps(cfg))
    acc = out.setdefault("account", {})
    acc["has_password"] = bool(acc.get("pass_md5"))
    acc["pass_md5"] = ""
    out["service"] = {"enabled": bool((out.get("service") or {}).get("enabled", True))}
    push = out.setdefault("push", {})
    raw_key = (cfg.get("push") or {}).get("token") or ""
    push["has_token"] = bool(raw_key.strip())
    push["token"] = ""
    push["provider"] = notify.provider_of(raw_key) if raw_key.strip() else ""
    push.pop("sendkey", None)
    auth = out.get("auth") or {}
    out["auth"] = {"enabled": bool(auth.get("password_hash"))}
    out["env_credentials"] = False
    out["data_dir"] = config.DATA_DIR
    out["config_path"] = config.CONFIG_PATH
    out["version"] = APP_VERSION
    out["started_at"] = APP_START
    out["server_time"] = config.now_local().isoformat(timespec="seconds")
    return out


class ConfigReq(BaseModel):
    device_sn: str | None = None
    product_key: str | None = None
    account_user: str | None = None
    account_password: str | None = None   # plaintext from UI; converted to md5
    events: dict | None = None
    preview: dict | None = None
    retry: dict | None = None
    retention: dict | None = None
    speed: int | None = None
    dirs: dict | None = None
    service: dict | None = None
    push: dict | None = None


def _cancel_queued_auto_tasks():
    con = db.connect()
    try:
        rows = con.execute("SELECT id, params FROM tasks WHERE status='queued'").fetchall()
        ids = []
        for r in rows:
            try:
                p = json.loads(r["params"])
            except Exception:
                p = {}
            if p.get("auto"):
                ids.append(r["id"])
        for tid in ids:
            con.execute("UPDATE tasks SET status='cancelled', finished_at=?, message='后台服务已暂停' WHERE id=?",
                        (int(time.time()), tid))
        con.commit()
        return len(ids)
    finally:
        con.close()


class ServiceReq(BaseModel):
    enabled: bool


@app.post("/api/service/state")
def set_service_state(req: ServiceReq):
    cfg = config.load_config()
    cfg.setdefault("service", {})["enabled"] = bool(req.enabled)
    config.save_config(cfg)
    cancelled = _cancel_queued_auto_tasks() if not req.enabled else 0
    return {"ok": True, "enabled": bool(req.enabled), "cancelled_auto_tasks": cancelled}


@app.put("/api/config")
def put_config(req: ConfigReq):
    cfg = config.load_config()
    creds_changed = False
    if req.device_sn:
        cfg["device_sn"] = req.device_sn.strip()
    if req.product_key:
        cfg["product_key"] = req.product_key.strip()
    if req.account_user is not None and req.account_user.strip():
        user = req.account_user.strip()
        if user != (cfg["account"].get("user") or ""):
            creds_changed = True
        cfg["account"]["user"] = user
    if req.account_password:
        cfg["account"]["pass_md5"] = hashlib.md5(req.account_password.encode()).hexdigest()
        creds_changed = True
    if req.service is not None and "enabled" in req.service:
        cfg.setdefault("service", {})["enabled"] = bool(req.service["enabled"])
    if req.events:
        ev = cfg.setdefault("events", {})
        for k in ("enabled", "interval_min", "lookback_days", "pad_before", "pad_after", "merge_gap"):
            if k in req.events:
                ev[k] = req.events[k]
        ev["enabled"] = bool(ev.get("enabled", True))
        ev["interval_min"] = max(1, int(ev.get("interval_min", 5)))
        ev["lookback_days"] = min(14, max(1, int(ev.get("lookback_days", 2))))
        ev["pad_before"] = max(0, int(ev.get("pad_before", 1)))
        ev["pad_after"] = max(0, int(ev.get("pad_after", 1)))
        ev["merge_gap"] = max(0, int(ev.get("merge_gap", 15)))
    if req.preview and "auto_event" in req.preview:
        cfg.setdefault("preview", {})["auto_event"] = bool(req.preview["auto_event"])
    if req.retry and "max_auto" in req.retry:
        try:
            cfg.setdefault("retry", {})["max_auto"] = min(3, max(0, int(req.retry["max_auto"])))
        except Exception:
            cfg.setdefault("retry", {})["max_auto"] = 2
    if req.retention:
        ret = cfg.setdefault("retention", {})
        if "days" in req.retention:
            try:
                ret["days"] = min(3650, max(0, int(req.retention["days"] or 0)))
            except Exception:
                ret["days"] = 0
        if "max_gb" in req.retention:
            try:
                ret["max_gb"] = min(100000, max(0.0, float(req.retention["max_gb"] or 0)))
            except Exception:
                ret["max_gb"] = 0
    if req.speed:
        cfg["speed"] = max(1, min(4, int(req.speed)))
    if req.dirs:
        for k in ("events", "recordings"):
            v = str(req.dirs.get(k) or "").strip().strip("/\\")
            if v and ".." not in v:
                cfg["dirs"][k] = v
    push_changed = False
    if req.push is not None:
        p = cfg.setdefault("push", {})
        old_key, old_base = p.get("token") or "", p.get("base_url") or ""
        old_channel = notify.normalize_channel(p.get("channel"))
        if "base_url" in req.push:
            bu = str(req.push.get("base_url") or "").strip().rstrip("/")
            if bu and not re.match(r"^https?://", bu, re.I):
                bu = "http://" + bu
            p["base_url"] = bu[:300]
        for k in ("notify_recording", "notify_failure", "notify_disk_warning"):
            if k in req.push:
                p[k] = bool(req.push[k])
        if "channel" in req.push:
            p["channel"] = notify.normalize_channel(req.push.get("channel"))
        sk = str(req.push.get("token") or "").strip()
        if sk:
            p["token"] = sk
        p.pop("sendkey", None)
        push_changed = ((p.get("token") != old_key) or (p.get("base_url") != old_base)
                        or (notify.normalize_channel(p.get("channel")) != old_channel))
    config.save_config(cfg)
    config.ensure_dirs(cfg)
    try:
        worker.get_worker()._apply_retention(cfg)
    except Exception:
        pass
    if creds_changed:
        reset_login_cache()
        db.set_meta("device_info", "")
    push_res = None
    if push_changed and (cfg.get("push") or {}).get("token"):
        ok, msg = notify.send_test(cfg)
        push_res = {"ok": ok, "message": msg}
    return {"ok": True, "push_test": push_res}
