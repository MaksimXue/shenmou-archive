"""Startup DB/disk reconciliation: mark missing recordings and report orphan files."""
import json
import os
import shutil
import time
from . import config, db


def _list_known(cfg):
    """Return set of absolute paths referenced by the database."""
    known = set()
    con = db.connect()
    try:
        rows = con.execute("SELECT id, path, thumb, preview, missing FROM recordings").fetchall()
    finally:
        con.close()
    for r in rows:
        if r["path"]:
            known.add(os.path.abspath(r["path"]))
        if r["thumb"]:
            known.add(os.path.abspath(os.path.join(config.dir_thumbs(cfg), os.path.basename(r["thumb"]))))
        if r["preview"]:
            known.add(os.path.abspath(os.path.join(config.dir_previews(cfg), os.path.basename(r["preview"]))))
    return known, rows


def _iter_candidate_files(cfg):
    roots = [config.dir_events(cfg), config.dir_recordings(cfg), config.dir_previews(cfg), config.dir_thumbs(cfg)]
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            # snapshots/ 与 events.json 由事件元数据管理，不视为孤儿
            if os.path.basename(dirpath) == "snapshots":
                continue
            for fn in filenames:
                if fn == "events.json" or fn.endswith(".part") or fn.endswith(".tmp"):
                    continue
                yield os.path.abspath(os.path.join(dirpath, fn))


def _find_orphans(cfg, known):
    out = []
    for p in _iter_candidate_files(cfg):
        if p not in known:
            try:
                out.append((p, os.path.getsize(p)))
            except OSError:
                pass
    return sorted(out)


def startup_reconcile(cfg=None):
    """核对数据库与磁盘；结果写入 meta.last_reconcile，供概览页展示。"""
    cfg = cfg or config.load_config()
    config.ensure_dirs(cfg)
    # 启动时清理崩溃/中断遗留的临时任务目录
    tmp_dir = config.dir_tmp(cfg)
    if os.path.isdir(tmp_dir):
        for name in os.listdir(tmp_dir):
            p = os.path.join(tmp_dir, name)
            try:
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
            except OSError:
                pass
    known, rows = _list_known(cfg)
    con = db.connect()
    missing_ids = []
    try:
        for r in rows:
            exists = bool(r["path"] and os.path.isfile(r["path"]))
            want = 0 if exists else 1
            if not exists:
                missing_ids.append(r["id"])
            if int(r["missing"] or 0) != want:
                con.execute("UPDATE recordings SET missing=? WHERE id=?", (want, r["id"]))
        con.commit()
    finally:
        con.close()
    orphans = _find_orphans(cfg, known)
    result = {
        "at": int(time.time()),
        "missing": len(missing_ids),
        "missing_ids": missing_ids[:100],
        "orphans": len(orphans),
        "orphan_bytes": sum(n for _p, n in orphans),
        "orphan_files": [os.path.relpath(p, config.DATA_DIR) for p, _n in orphans[:100]],
    }
    db.set_meta("last_reconcile", json.dumps(result, ensure_ascii=False))
    return result


def get_reconcile():
    raw = db.get_meta("last_reconcile")
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass
    return {"at": 0, "missing": 0, "missing_ids": [], "orphans": 0, "orphan_bytes": 0, "orphan_files": []}


def clean_orphans(cfg=None):
    cfg = cfg or config.load_config()
    known, _rows = _list_known(cfg)
    orphans = _find_orphans(cfg, known)
    data_root = os.path.abspath(config.DATA_DIR)
    removed, freed = 0, 0
    for p, size in orphans:
        if not p.startswith(data_root + os.sep):
            continue
        try:
            os.remove(p)
            removed += 1
            freed += size
        except OSError:
            pass
    startup_reconcile(cfg)
    return {"ok": True, "removed": removed, "freed": freed}


def remove_missing(cfg=None):
    """删除数据库里文件已丢失的录像记录，并标记事件窗口避免重复下载。"""
    cfg = cfg or config.load_config()
    con = db.connect()
    try:
        rows = con.execute("SELECT id FROM recordings WHERE missing=1").fetchall()
        ids = [r["id"] for r in rows]
        for rid in ids:
            con.execute("UPDATE event_windows SET recording_id=-1 WHERE recording_id=?", (rid,))
            con.execute("DELETE FROM recordings WHERE id=?", (rid,))
        con.commit()
    finally:
        con.close()
    startup_reconcile(cfg)
    return {"ok": True, "removed": len(ids)}
