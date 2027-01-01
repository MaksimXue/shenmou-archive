"""Lightweight in-memory + file logging and diagnostic package builder."""
import collections
import datetime
import io
import json
import os
import platform
import shutil
import sys
import threading
import time
import zipfile

from . import config, db

_LOCK = threading.Lock()
_RING = collections.deque(maxlen=800)
LOG_FILE_MAX = 512 * 1024


def _log_path():
    return os.path.join(config.DATA_DIR, "logs", "app.log")


def add(msg, level="INFO", source="app"):
    line = "[%s] [%s] [%s] %s" % (
        datetime.datetime.now(config.TZ8).strftime("%Y-%m-%d %H:%M:%S"),
        level, source, str(msg).replace("\r", " ").replace("\n", " "))
    with _LOCK:
        _RING.append(line)
        try:
            p = _log_path()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if os.path.exists(p) and os.path.getsize(p) > LOG_FILE_MAX:
                with open(p, "rb") as f:
                    f.seek(-LOG_FILE_MAX // 2, os.SEEK_END)
                    tail = f.read()
                with open(p, "wb") as f:
                    f.write(tail)
            with open(p, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
    try:
        if sys.stdout:
            print(line, flush=True)
    except Exception:
        pass


def recent(lines=200):
    with _LOCK:
        data = list(_RING)
    if data:
        return data[-max(1, min(800, int(lines or 200))):]
    p = _log_path()
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                return [x.rstrip("\n") for x in f.readlines()[-max(1, min(800, int(lines or 200))):]]
        except Exception:
            pass
    return []


def _sanitize_config(cfg):
    c = json.loads(json.dumps(cfg, ensure_ascii=False))
    acc = c.get("account") or {}
    acc.pop("pass_md5", None)
    acc["has_password"] = bool((cfg.get("account") or {}).get("pass_md5"))
    c["account"] = acc
    c["auth"] = {"enabled": bool((cfg.get("auth") or {}).get("password_hash")),
                 "share_epoch": (cfg.get("auth") or {}).get("share_epoch", 0)}
    push = c.get("push") or {}
    tk = push.get("token") or ""
    push.pop("sendkey", None)
    if tk:
        push["token"] = tk[:4] + "***"
    c["push"] = push
    return c


def build_diagnostics(app_version="", started_at=0):
    cfg = config.load_config()
    now = int(time.time())
    con = db.connect()
    try:
        rec_cnt = con.execute("SELECT COUNT(*) c, COALESCE(SUM(size),0) s FROM recordings").fetchone()
        kinds = {r["kind"]: {"count": r["c"], "size": r["s"]} for r in con.execute(
            "SELECT kind, COUNT(*) c, COALESCE(SUM(size),0) s FROM recordings GROUP BY kind").fetchall()}
        tasks = con.execute("SELECT id,type,title,status,progress,message,created_at,started_at,finished_at "
                            "FROM tasks ORDER BY id DESC LIMIT 100").fetchall()
        links = con.execute("SELECT COUNT(*) c FROM share_links").fetchone()["c"]
    finally:
        con.close()
    try:
        usage = shutil.disk_usage(config.DATA_DIR)
        disk = {"total": usage.total, "used": usage.used, "free": usage.free}
    except Exception:
        disk = {}
    raw_rec = db.get_meta("last_reconcile") or "{}"
    try:
        rec = json.loads(raw_rec)
    except Exception:
        rec = {}
    info = {
        "version": app_version,
        "started_at": started_at,
        "uptime_seconds": max(0, now - int(started_at or now)),
        "generated_at": now,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "data_dir": config.DATA_DIR,
        "recordings": {"count": rec_cnt["c"], "size": rec_cnt["s"], "by_kind": kinds},
        "disk": disk,
        "reconcile": rec,
        "share_links": links,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("diagnostics.txt",
                   "\n".join("%s: %s" % (k, json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                             for k, v in info.items()))
        z.writestr("config.sanitized.json", json.dumps(_sanitize_config(cfg), ensure_ascii=False, indent=2))
        z.writestr("tasks.json", json.dumps([dict(r) for r in tasks], ensure_ascii=False, indent=1))
        z.writestr("logs/app.log", "\n".join(recent(400)))
    return buf.getvalue()
