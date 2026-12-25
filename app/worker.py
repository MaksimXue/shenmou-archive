"""Background worker: task queue, scheduler (event polling + retention), task executors."""
import datetime, json, os, shutil, threading, time, traceback, uuid
from . import config, db, events, logs, notify
from .auth import AccountSession
from . import vod


def enqueue_task(ttype, title, params):
    con = db.connect()
    try:
        cur = con.execute(
            "INSERT INTO tasks(type,title,status,params,created_at) VALUES(?,?,'queued',?,?)",
            (ttype, title, json.dumps(params, ensure_ascii=False), int(time.time())))
        con.commit()
        logs.add(f"enqueue #{cur.lastrowid} [{ttype}] {title}", source="task")
        return cur.lastrowid
    finally:
        con.close()


def update_task(tid, **kw):
    if not kw:
        return
    cols = ", ".join(f"{k}=?" for k in kw)
    con = db.connect()
    try:
        con.execute(f"UPDATE tasks SET {cols} WHERE id=?", list(kw.values()) + [tid])
        con.commit()
    finally:
        con.close()


def get_task(tid):
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        return db.row_to_dict(r)
    finally:
        con.close()


def unique_path(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    for i in range(2, 1000):
        p = f"{base}_{i}{ext}"
        if not os.path.exists(p):
            return p
    return f"{base}_{int(time.time())}{ext}"


class Worker:
    def __init__(self):
        self._stop = threading.Event()
        self._thread = None
        self._preview_thread = None
        self._last_scan_enqueue = 0.0
        self._last_tick = 0.0
        self._started_at = time.time()
        self._last_msg = ""

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="archive-worker", daemon=True)
        self._preview_thread = threading.Thread(target=self._preview_loop, name="preview-worker", daemon=True)
        self._thread.start()
        self._preview_thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self._preview_thread:
            self._preview_thread.join(timeout=5)

    # ---------------- main loop ----------------
    def _run(self):
        # initial scan shortly after boot
        time.sleep(2.0)
        self._last_tick = time.time()
        self._scheduler_tick(first=True)
        while not self._stop.is_set():
            try:
                now = time.time()
                if now - self._last_tick >= 5.0:
                    self._last_tick = now
                    self._scheduler_tick()
                task = self._claim_next()
                if task:
                    self._execute(task)
                else:
                    self._stop.wait(0.8)
            except Exception:
                traceback.print_exc()
                self._stop.wait(2.0)

    def _preview_loop(self):
        """转码预览独立线程，不占用事件扫描与录像下载的串行队列。"""
        while not self._stop.is_set():
            try:
                task = self._claim_preview()
                if task:
                    self._execute(task)
                else:
                    self._stop.wait(0.8)
            except Exception:
                traceback.print_exc()
                self._stop.wait(2.0)

    def _claim(self, where):
        con = db.connect()
        try:
            r = con.execute(f"SELECT * FROM tasks WHERE status='queued' AND {where} ORDER BY id LIMIT 1").fetchone()
            if not r:
                return None
            t = db.row_to_dict(r)
            cur = con.execute("UPDATE tasks SET status='running', started_at=?, message='启动中' WHERE id=? AND status='queued'",
                              (int(time.time()), t["id"]))
            con.commit()
            if cur.rowcount == 0:
                return None
            t["status"] = "running"
            return t
        finally:
            con.close()

    def _claim_next(self):
        return self._claim("type!='preview'")

    def _claim_preview(self):
        return self._claim("type='preview'")

    # ---------------- scheduler ----------------
    def _scheduler_tick(self, first=False):
        cfg = config.load_config()
        now = time.time()
        # 0) 后台服务总开关（网页设置里可暂停/启动）
        if not (cfg.get("service") or {}).get("enabled", True):
            return
        # 1) event polling
        ev_cfg = cfg.get("events") or {}
        if ev_cfg.get("enabled", True) and self._has_credentials(cfg):
            interval = max(1, int(ev_cfg.get("interval_min", 5))) * 60
            last = float(db.get_meta("last_event_scan", "0") or 0)
            if first or now - last >= interval:
                con = db.connect()
                pending = con.execute("SELECT COUNT(*) c FROM tasks WHERE type='scan' AND status IN ('queued','running')").fetchone()["c"]
                con.close()
                if pending == 0 and now - self._last_scan_enqueue > 15:
                    self._last_scan_enqueue = now
                    days = max(1, int(ev_cfg.get("lookback_days", 2)))
                    dates = [(config.now_local().date() - datetime.timedelta(days=i)).strftime("%Y-%m-%d")
                             for i in range(days)][::-1]
                    enqueue_task("scan", f"扫描事件 {'/'.join(dates)}", {"dates": dates, "auto": True})
        # 2) 自动保留与磁盘告警
        if now - float(db.get_meta("last_retention_check", "0") or 0) >= 600:
            db.set_meta("last_retention_check", str(now))
            try:
                self._apply_retention(cfg)
            except Exception:
                traceback.print_exc()

    def _has_credentials(self, cfg):
        acc = cfg.get("account") or {}
        return bool((acc.get("user") or "").strip() and (acc.get("pass_md5") or "").strip())

    # ---------------- task execution ----------------
    def _execute(self, task):
        tid = task["id"]
        params = task.get("params") or {}
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except Exception:
                params = {}
        try:
            ttype = task["type"]
            if ttype == "scan":
                result = self._run_scan(task, params)
            elif ttype == "preview":
                result = self._run_preview(task, params)
            else:
                result = self._run_download(task, params)
            update_task(tid, status="done", progress=1.0,
                        result=json.dumps(result, ensure_ascii=False), finished_at=int(time.time()),
                        message=result.get("message", "完成"))
            if ttype in ("event", "range"):
                try:
                    self._apply_retention(config.load_config())
                except Exception:
                    traceback.print_exc()
        except vod.DownloadCancelled as e:
            try:
                summary = json.loads(str(e))
            except Exception:
                summary = {}
            saved = self._finish_partial(task, params if isinstance(params, dict) else {}, summary)
            update_task(tid, status="cancelled", finished_at=int(time.time()),
                        message="已取消，已保存已下载部分" if saved else "已取消")
        except Exception as e:
            traceback.print_exc()
            err = str(e)[:400]
            cfg = config.load_config()
            if task["type"] == "preview" and ("录像不存在" in err or "录像文件不存在" in err):
                # 录像已被删除：跳过转码，不作为失败任务推送
                update_task(tid, status="cancelled", finished_at=int(time.time()),
                            message="录像已删除，跳过转码")
                return
            retry_tid = self._maybe_auto_retry(task, params if isinstance(params, dict) else {}, err, cfg)
            if retry_tid:
                update_task(tid, status="failed", finished_at=int(time.time()),
                            result=json.dumps({"auto_retried": True, "retry_task_id": retry_tid},
                                              ensure_ascii=False),
                            message=f"失败（已自动重试，新任务 #{retry_tid}）：{err}")
            else:
                update_task(tid, status="failed", finished_at=int(time.time()), message=f"失败: {err}")
            if task["type"] == "scan":
                self._set_scan_state(False, f"扫描失败：{err}", error=err)
            elif not retry_tid:
                try:
                    notify.notify_task_failed(cfg, task, err)
                except Exception:
                    traceback.print_exc()
        finally:
            if task["type"] == "scan":
                self._cleanup_scan_tasks()

    @staticmethod
    def _maybe_auto_retry(task, params, err, cfg):
        """仅对瞬时网络/鉴权类错误自动重排，永久错误不重试；返回新任务 ID 或 0。"""
        if task["type"] not in ("event", "range"):
            return 0
        low = err.lower()
        permanent = ("设备未返回视频数据", "mux failed", "no video data", "转码失败",
                     "录像文件不存在", "参数错误", "日期格式错误", "超出保留范围")
        if any(k.lower() in low for k in permanent):
            return 0
        transient = ("timeout", "timed out", "idle timeout", "connection", "socket", "eof",
                     "ssl", "tunnel", "500", "502", "503", "504", "429", "401", "403",
                     "token", "login", "publish failed", "subscribe failed", "getServerInfo",
                     "getSmmServerInfo", "mqtt", "broken pipe", "reset by peer",
                     "设备离线", "网络", "暂时", "重连")
        if not any(k.lower() in low for k in transient):
            return 0
        try:
            max_auto = max(0, min(3, int((cfg.get("retry") or {}).get("max_auto", 2))))
        except Exception:
            max_auto = 2
        attempt = int(params.get("retry_count") or 0) + 1
        if attempt > max_auto:
            return 0
        new_params = dict(params)
        new_params["retry_count"] = attempt
        new_params["auto"] = True
        title = str(task["title"]).split(" (自动重试")[0] + f" (自动重试 {attempt}/{max_auto})"
        return enqueue_task(task["type"], title, new_params)

    def _set_scan_state(self, ok, message, error="", dates=None, new=None):
        info = {"at": int(time.time()), "ok": bool(ok), "message": message, "error": error or "",
                "dates": dates or [], "new": new}
        db.set_meta("scan_state", json.dumps(info, ensure_ascii=False))
        logs.add(f"scan {'OK' if ok else 'FAIL'}: {message}" + (f" | {error}" if error else ""),
                 level="INFO" if ok else "ERROR", source="scan")

    def _cleanup_scan_tasks(self):
        con = db.connect()
        try:
            con.execute("DELETE FROM tasks WHERE type='scan' AND status IN ('done','failed','cancelled')")
            con.commit()
        finally:
            con.close()

    def _remember_device(self, cfg, dev):
        """记录设备信息，并在 SN/ProductKey 未配置时自动回填配置，返回 (sn, product_key)。"""
        sn = (dev.get("deviceName") or cfg.get("device_sn") or "").strip()
        pk = (dev.get("productKey") or cfg.get("product_key") or "").strip()
        keep = {k: dev.get(k) for k in ("id", "deviceName", "devModel", "productKey",
                                         "firmwareVersion", "status", "deviceSource", "deviceNickname")}
        try:
            db.set_meta("device_info", json.dumps(keep, ensure_ascii=False))
        except Exception:
            pass
        changed = False
        if not (cfg.get("device_sn") or "").strip() and sn:
            cfg["device_sn"] = sn
            changed = True
        if not (cfg.get("product_key") or "").strip() and pk:
            cfg["product_key"] = pk
            changed = True
        if changed:
            try:
                config.save_config(cfg)
            except Exception:
                pass
        return sn, pk

    def _effective_device(self, cfg):
        """取有效的设备 SN 与 ProductKey；未填写时自动从设备列表获取并回填。"""
        sn = (cfg.get("device_sn") or "").strip()
        pk = (cfg.get("product_key") or "").strip()
        if sn and pk:
            return sn, pk
        cached = None
        try:
            c = json.loads(db.get_meta("device_info") or "{}")
            if c.get("deviceName") and c.get("productKey"):
                cached = c
        except Exception:
            pass
        if cached and (not sn or cached.get("deviceName") == sn):
            return self._remember_device(cfg, cached)
        dev = AccountSession(cfg).get_device()
        return self._remember_device(cfg, dev)

    def _run_scan(self, task, params):
        cfg = config.load_config()
        dates = params.get("dates") or [config.now_local().strftime("%Y-%m-%d")]
        self._task_msg(task["id"], f"获取设备信息…")
        sess = AccountSession(cfg)
        dev = sess.get_device()
        sn, _pk = self._remember_device(cfg, dev)
        sn = sn or "device"
        did = dev.get("id")
        total_enq = 0
        for i, day in enumerate(dates):
            self._task_msg(task["id"], f"扫描 {day} ({i + 1}/{len(dates)})…")
            rows = events.scan_day(cfg, sn, day, did, progress=lambda m: self._task_msg(task["id"], f"{day}: {m}"))
            total_enq += events.enqueue_event_windows(cfg, sn, day, rows, enqueue_task)
        now_ts = int(time.time())
        db.set_meta("last_event_scan", str(now_ts))
        msg = f"扫描完成：新增 {total_enq} 个事件片段任务（{len(dates)} 天）"
        self._set_scan_state(True, msg, dates=dates, new=total_enq)
        return {"message": msg, "enqueued": total_enq}

    def _task_msg(self, tid, msg):
        update_task(tid, message=msg[:300])

    def _progress_cb(self, tid):
        def cb(info):
            if not info["video_frames"]:
                msg = f"等待设备回传数据… 已用时 {info['elapsed']}s"
            else:
                msg = (f"{info['pct'] * 100:.1f}% | 视频帧 {info['video_frames']} | "
                       f"{info['video_bytes'] / 1048576:.2f} MB | 用时 {info['elapsed']}s")
            update_task(tid, progress=min(0.99, float(info["pct"])), message=msg)
        return cb

    def _cancel_cb(self, tid):
        state = {"t": 0.0, "v": False}
        def cb():
            now = time.time()
            if now - state["t"] >= 1.0:
                state["t"] = now
                con = db.connect()
                try:
                    r = con.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()
                    state["v"] = bool(r and r["status"] == "cancelled")
                finally:
                    con.close()
            return state["v"]
        return cb

    def _log_cb(self, tid):
        last = {"t": 0.0}
        def cb(msg):
            now = time.time()
            if now - last["t"] > 1.5:
                last["t"] = now
                update_task(tid, message=str(msg)[:300])
        return cb

    def _download_with_retry(self, cfg, sn, pk, start, stop, out_prefix, tid):
        sess = AccountSession(cfg)
        last_err = None
        for attempt in range(2):
            try:
                tok = sess.token() if attempt == 0 else sess.relogin()
                return vod.download_range(
                    tok, sn, pk, start, stop, out_prefix,
                    speed=2,
                    idle_done=10.0,
                    progress_cb=self._progress_cb(tid),
                    cancel_cb=self._cancel_cb(tid),
                    log_cb=self._log_cb(tid))
            except vod.DownloadCancelled:
                raise
            except Exception as e:
                last_err = e
                msg = str(e)
                if attempt == 0 and any(k in msg for k in ("401", "token", "login", "publish failed", "subscribe failed", "getSmmServerInfo", "getServerInfo")):
                    continue
                raise
        raise last_err

    def _run_download(self, task, params):
        cfg = config.load_config()
        config.ensure_dirs(cfg)
        sn, pk = self._effective_device(cfg)
        sn = sn or "device"
        kind = params.get("kind") or ("event" if task["type"] == "event" else "range")
        start = int(params["start"])
        stop = int(params["stop"])
        date = params.get("date") or config.ts_to_local(start).strftime("%Y-%m-%d")
        tmp_dir = os.path.join(config.dir_tmp(cfg), f"task_{task['id']}_{uuid.uuid4().hex[:8]}")
        os.makedirs(tmp_dir, exist_ok=True)
        out_prefix = os.path.join(tmp_dir, "clip")
        try:
            summary = self._download_with_retry(cfg, sn, pk, start, stop, out_prefix, task["id"])
        except vod.DownloadCancelled as e:
            # let _execute finish partial; cleanup tmp later there
            self._pending_tmp = getattr(self, "_pending_tmp", {})
            self._pending_tmp[task["id"]] = tmp_dir
            raise
        except Exception:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise
        try:
            return self._finalize_recording(task, params, kind, sn, date, tmp_dir, out_prefix + ".mp4", summary)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _finish_partial(self, task, params, summary):
        tid = task["id"]
        tmp_dir = getattr(self, "_pending_tmp", {}).pop(tid, None)
        if not tmp_dir:
            return False
        cfg = config.load_config()
        kind = params.get("kind") or "range"
        sn = (params.get("sn") or "").strip() or self._effective_device(cfg)[0] or "device"
        start = int(params.get("start", 0))
        stop = int(params.get("stop", 0))
        date = params.get("date") or config.ts_to_local(start).strftime("%Y-%m-%d")
        mp4 = os.path.join(tmp_dir, "clip.mp4")
        saved = False
        try:
            if os.path.exists(mp4) and os.path.getsize(mp4) > 1000:
                self._finalize_recording(task, params, kind, sn, date, tmp_dir, mp4, summary, partial=True)
                saved = True
        except Exception:
            traceback.print_exc()
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        return saved

    def _finalize_recording(self, task, params, kind, sn, date, tmp_dir, mp4_path, summary, partial=False):
        cfg = config.load_config()
        start = int(params["start"])
        stop = int(params["stop"])
        st_local = config.ts_to_local(start)
        en_local = config.ts_to_local(stop)
        if kind == "event":
            base_dir = os.path.join(config.dir_events(cfg), sn, date, "clips")
            labels = events.safe_label(params.get("labels") or "事件")
            fname = f"{st_local.strftime('%H%M%S')}-{en_local.strftime('%H%M%S')}_{labels}.mp4"
        else:
            base_dir = os.path.join(config.dir_recordings(cfg), sn, date)
            fname = f"{st_local.strftime('%H%M%S')}-{en_local.strftime('%H%M%S')}.mp4"
        os.makedirs(base_dir, exist_ok=True)
        dest = unique_path(os.path.join(base_dir, fname))
        shutil.move(mp4_path, dest)
        info = vod.probe_media(dest) or {}
        duration = info.get("duration") or summary.get("last_pts_ms", 0) / 1000.0
        size = os.path.getsize(dest)
        title = task["title"]
        if partial:
            title += "（部分）"
        # thumbnail
        thumb_name = uuid.uuid4().hex[:16] + ".jpg"
        thumb_path = os.path.join(config.dir_thumbs(cfg), thumb_name)
        has_thumb = vod.make_thumbnail(dest, thumb_path)
        rel_path = os.path.relpath(dest, config.DATA_DIR).replace("\\", "/")
        ev_list = params.get("event_ids") or []
        con = db.connect()
        try:
            cur = con.execute(
                "INSERT INTO recordings(kind,title,path,rel_path,date,start_ts,end_ts,duration,size,width,height,codec,"
                "events,thumb,preview,source,task_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (kind, title, dest, rel_path, date, start, stop, float(duration or 0), int(size),
                 int(info.get("width") or 0), int(info.get("height") or 0), info.get("codec") or "hevc",
                 json.dumps(ev_list, ensure_ascii=False), thumb_name if has_thumb else "", "",
                 "auto" if params.get("auto", True) else "manual", task["id"], int(time.time())))
            con.commit()
            rid = cur.lastrowid
            if kind == "event":
                con.execute(
                    "INSERT INTO event_windows(date,start_ts,end_ts,event_ids,labels,recording_id,created_at) VALUES(?,?,?,?,?,?,?)",
                    (date, start, stop, json.dumps(ev_list, ensure_ascii=False), params.get("labels") or "",
                     rid, int(time.time())))
                con.commit()
        finally:
            con.close()
        if kind == "event" and ev_list:
            clip_rel = os.path.relpath(dest, os.path.join(config.dir_events(cfg), sn, date)).replace("\\", "/")
            events.update_event_clip(date, sn, ev_list, clip_rel)
        # 新的事件录像时间区间包含旧的更短视频时，删除旧录像，避免重复
        removed_ids = []
        if kind == "event" and not partial and params.get("replace_ids"):
            removed_ids = self._remove_recordings(params.get("replace_ids"), keep_id=rid)
        msg = (f"完成: {os.path.basename(dest)} | {duration:.1f}s | {size / 1048576:.2f}MB"
               + (" | 已替换旧片段" if removed_ids else "")
               + ("" if summary.get("complete_signal") else " | 未收到完成信令"))
        try:
            notify.notify_new_recording(config.load_config(), {
                "kind": kind, "title": task["title"].replace("（部分）", ""),
                "start_ts": start, "end_ts": stop, "duration": duration, "size": size,
                "width": int(info.get("width") or 0), "height": int(info.get("height") or 0),
                "recording_id": rid,
            })
        except Exception:
            traceback.print_exc()
        # 事件片段下载完成后自动提交兼容预览转码
        if kind == "event" and not partial and (cfg.get("preview") or {}).get("auto_event"):
            try:
                enqueue_task("preview", f"转码预览: {title}", {"recording_id": rid, "auto": True})
            except Exception:
                traceback.print_exc()
        return {
            "message": msg, "recording_id": rid, "path": dest, "rel_path": rel_path,
            "duration": duration, "size": size, "video_frames": summary.get("video_frames", 0),
            "complete_signal": summary.get("complete_signal", False),
            "replaced_ids": removed_ids,
            "cancelled": partial,
        }

    def _remove_recordings(self, ids, keep_id=None, suppress_redownload=False):
        """删除指定录像（数据库记录 + 文件 + 缩略图/预览），返回被删除的录像字典列表。"""
        removed = []
        cfg = config.load_config()
        con = db.connect()
        try:
            for old_id in ids or []:
                try:
                    old_id = int(old_id)
                except Exception:
                    continue
                if keep_id is not None and old_id == int(keep_id):
                    continue
                r = con.execute("SELECT * FROM recordings WHERE id=?", (old_id,)).fetchone()
                if not r:
                    continue
                if suppress_redownload:
                    con.execute("UPDATE event_windows SET recording_id=-1 WHERE recording_id=?", (old_id,))
                else:
                    con.execute("DELETE FROM event_windows WHERE recording_id=?", (old_id,))
                con.execute("DELETE FROM recordings WHERE id=?", (old_id,))
                removed.append(dict(r))
            con.commit()
        finally:
            con.close()
        for r in removed:
            paths = [r.get("path")]
            if r.get("thumb"):
                paths.append(os.path.join(config.dir_thumbs(cfg), r["thumb"]))
            if r.get("preview"):
                paths.append(os.path.join(config.dir_previews(cfg), r["preview"]))
            for p in paths:
                try:
                    if p and os.path.exists(p):
                        os.remove(p)
                except OSError:
                    pass
        return removed

    def _run_preview(self, task, params):
        rid = int(params["recording_id"])
        con = db.connect()
        try:
            r = con.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
        finally:
            con.close()
        if not r:
            raise RuntimeError("录像不存在")
        src = r["path"]
        if not os.path.exists(src):
            raise RuntimeError("录像文件不存在")
        cfg = config.load_config()
        os.makedirs(config.dir_previews(cfg), exist_ok=True)
        out_name = f"{rid}.mp4"
        dst = os.path.join(config.dir_previews(cfg), out_name)
        self._task_msg(task["id"], "转码预览(720p)中…")
        ok, err = vod.transcode_preview(src, dst)
        if not ok:
            raise RuntimeError(f"转码失败: {err}")
        con = db.connect()
        try:
            con.execute("UPDATE recordings SET preview=? WHERE id=?", (out_name, rid))
            con.commit()
        finally:
            con.close()
        return {"message": "预览转码完成", "recording_id": rid, "preview": out_name}

    def _apply_retention(self, cfg):
        """按保留天数 / 空间上限删除最旧录像，并在磁盘紧张或触发清理时推送告警。"""
        ret = cfg.get("retention") or {}
        try:
            days = max(0, int(ret.get("days") or 0))
        except Exception:
            days = 0
        try:
            max_gb = max(0.0, float(ret.get("max_gb") or 0))
        except Exception:
            max_gb = 0.0
        con = db.connect()
        try:
            rows = con.execute(
                "SELECT id, size, start_ts, created_at, path, locked, missing FROM recordings "
                "ORDER BY COALESCE(start_ts, created_at) ASC, id ASC").fetchall()
        finally:
            con.close()
        now = int(time.time())
        # 实时校验文件存在性，避免文件已丢失的记录仍按旧大小计入占用而误删正常录像
        missing_now, valid = [], []
        for r in rows:
            if r["path"] and os.path.isfile(r["path"]):
                valid.append(r)
            elif not r["missing"]:
                missing_now.append(r["id"])
        if missing_now:
            con = db.connect()
            try:
                con.executemany("UPDATE recordings SET missing=1 WHERE id=?", [(x,) for x in missing_now])
                con.commit()
            finally:
                con.close()
        cutoff = now - days * 86400
        remove_ids = []
        if days > 0:
            for r in valid:
                if int(r["locked"] or 0):
                    continue
                if (r["start_ts"] or r["created_at"] or now) < cutoff:
                    remove_ids.append(r["id"])
        keep = [r for r in valid if r["id"] not in remove_ids]
        total_size = sum(int(r["size"] or 0) for r in keep)
        limit_bytes = max_gb * 1024 ** 3
        if max_gb > 0:
            for r in keep:
                if total_size <= limit_bytes:
                    break
                if int(r["locked"] or 0):
                    continue  # 锁定项计入占用但永不删除
                remove_ids.append(r["id"])
                total_size -= int(r["size"] or 0)
        removed, freed = [], 0
        if remove_ids:
            removed = self._remove_recordings(remove_ids, suppress_redownload=True)
            freed = sum(int(r.get("size") or 0) for r in removed)
            db.set_meta("last_retention", json.dumps(
                {"at": now, "count": len(removed), "freed": freed}, ensure_ascii=False))
            logs.add(f"retention removed {len(removed)} recordings, freed {freed / 1048576:.1f} MB", source="retention")
        push = cfg.get("push") or {}
        if push.get("notify_disk_warning", True) and (push.get("sendkey") or "").strip():
            usage = shutil.disk_usage(config.DATA_DIR)
            pct = round(usage.used / usage.total * 100) if usage.total else 0
            today = config.now_local().strftime("%Y-%m-%d")
            warn = pct >= 90 or (max_gb > 0 and bool(removed) and total_size >= limit_bytes * 0.95)
            if warn and db.get_meta("last_disk_warn_date") != today:
                db.set_meta("last_disk_warn_date", today)
                try:
                    notify.notify_disk_warning(cfg, pct, freed, len(removed), usage)
                except Exception:
                    traceback.print_exc()


_worker = None


def get_worker():
    global _worker
    if _worker is None:
        _worker = Worker()
    return _worker
