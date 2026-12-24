"""Event listing, snapshots, metadata and merged download windows."""
import datetime, json, os, re, time
import requests
from . import config, db
from .auth import AccountSession, call_api

TZ8 = config.TZ8
LABEL_SAFE = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def day_bounds_ts(day):
    """'YYYY-MM-DD' -> (start_ts, end_ts_exclusive) in Asia/Shanghai."""
    y, m, d = [int(x) for x in day.split("-")]
    s = datetime.datetime(y, m, d, tzinfo=TZ8)
    e = s + datetime.timedelta(days=1)
    return int(s.timestamp()), int(e.timestamp())


def day_range_ms(day):
    y, m, d = [int(x) for x in day.split("-")]
    s = datetime.datetime(y, m, d, tzinfo=TZ8)
    e = s + datetime.timedelta(days=1) - datetime.timedelta(milliseconds=1)
    return int(s.timestamp() * 1000), int(e.timestamp() * 1000)


def safe_label(label):
    return LABEL_SAFE.sub("_", (label or "事件").strip())[:40]


def list_devices():
    def fn(c):
        st, h, d = c.raw("POST", "/user/api/v2/allGroupDeviceList", {})
        return st, d
    st, d = call_api(fn)
    if not isinstance(d, dict) or d.get("code") != 0:
        raise RuntimeError(f"device list failed: {st} {str(d)[:150]}")
    out = []
    for g in d.get("data", []) or []:
        for dev in g.get("deviceList", []) or []:
            out.append(dev)
    return out


def find_device(cfg=None):
    cfg = cfg or config.load_config()
    sess = AccountSession(cfg)
    dev = sess.get_device()
    return dev


def query_events(device_id, day, page_size=100, max_pages=40):
    begin_ms, end_ms = day_range_ms(day)
    events = []
    seen = set()
    for page in range(1, max_pages + 1):
        body = {"deviceIds": [device_id], "beginTime": begin_ms, "endTime": end_ms,
                "pageNo": page, "pageSize": page_size}

        def fn(c, body=body):
            st, h, d = c.raw("POST", "/message/api/v1/event/query", body)
            return st, d
        st, d = call_api(fn)
        if not isinstance(d, dict) or d.get("code") != 0:
            raise RuntimeError(f"event query failed: {st} {str(d)[:150]}")
        data = d.get("data") or {}
        rows = data.get("eventQueryRespDTOs") or []
        new = 0
        for e in rows:
            eid = e.get("eventId")
            if eid and eid not in seen:
                seen.add(eid)
                events.append(e)
                new += 1
        if not rows or new == 0:
            break
    return events


def parse_event_window(ev, pad_before=1, pad_after=1):
    """Return (first_ts, stop_ts, duration, label)."""
    p = {}
    try:
        p = json.loads(ev.get("payload") or "{}")
    except Exception:
        pass
    first = None
    dur = None
    try:
        ext = json.loads(p.get("Ext") or "{}")
        if ext.get("firstFrameTime"):
            first = int(ext["firstFrameTime"])
    except Exception:
        pass
    try:
        base = json.loads(p.get("BaseExt") or "{}")
        if base.get("EventDuration"):
            dur = int(base["EventDuration"])
    except Exception:
        pass
    if first is None:
        et = ev.get("eventTime") or ""
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                first = int(datetime.datetime.strptime(et[:19], fmt).replace(tzinfo=TZ8).timestamp())
                break
            except Exception:
                continue
    if first is None:
        first = int(time.time())
    if not dur or dur <= 0:
        dur = 6
    label = ev.get("alarmName") or f"事件{ev.get('alarmType', '')}"
    return first, first + dur, dur, label


def _event_day_dir(cfg, sn, day):
    d = os.path.join(config.dir_events(cfg), sn, day)
    os.makedirs(os.path.join(d, "snapshots"), exist_ok=True)
    os.makedirs(os.path.join(d, "clips"), exist_ok=True)
    return d


def download_snapshot(url, path, session):
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return True
    for attempt in range(3):
        try:
            r = session.get(url, timeout=30)
            if r.status_code == 200 and r.content[:3] == b"\xff\xd8\xff":
                tmp = path + ".part"
                with open(tmp, "wb") as f:
                    f.write(r.content)
                os.replace(tmp, path)
                return True
        except Exception:
            pass
        time.sleep(1.2 * (attempt + 1))
    return False


def scan_day(cfg, sn, day, device_id, progress=None):
    """Fetch events of a day, download snapshots, update events.json. Return list of event records."""
    evs = query_events(device_id, day)
    day_dir = _event_day_dir(cfg, sn, day)
    json_path = os.path.join(day_dir, "events.json")
    existing = {}
    if os.path.exists(json_path):
        try:
            for x in json.load(open(json_path, encoding="utf-8")):
                existing[x["eventId"]] = x
        except Exception:
            existing = {}
    sess = requests.Session()
    pad_b = int(cfg["events"].get("pad_before", 1))
    pad_a = int(cfg["events"].get("pad_after", 1))
    for i, ev in enumerate(evs):
        eid = ev["eventId"]
        first, stop, dur, label = parse_event_window(ev, pad_b, pad_a)
        ts_tag = ev.get("eventTime", "").replace(":", "").replace(" ", "_").replace("-", "")
        img_name = f"{ts_tag}_{safe_label(label)}_{eid.split('_')[-1]}.jpg"
        img_path = os.path.join(day_dir, "snapshots", img_name)
        ok = False
        if ev.get("picUrl"):
            ok = download_snapshot(ev["picUrl"], img_path, sess)
        prev = existing.get(eid, {})
        rec = dict(ev)
        rec["snapshot"] = f"snapshots/{img_name}" if ok else prev.get("snapshot")
        rec["clipStart"] = first - pad_b
        rec["clipStop"] = stop + pad_a
        rec["eventDuration"] = dur
        rec["alarmLabel"] = label
        rec["archivedAt"] = prev.get("archivedAt") or config.now_local().isoformat(timespec="seconds")
        rec["clip"] = prev.get("clip")
        existing[eid] = rec
        if progress and i % 5 == 0:
            progress(f"事件 {i + 1}/{len(evs)}")
    rows = sorted(existing.values(), key=lambda x: x.get("clipStart") or 0)
    tmp = json_path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    os.replace(tmp, json_path)
    return rows


def merge_windows(events, gap=15):
    """events: list of dicts with clipStart/clipStop/eventId/alarmLabel. Return merged windows."""
    items = []
    for e in events:
        s = e.get("clipStart")
        t = e.get("clipStop")
        if s is None or t is None:
            continue
        items.append({"start": int(s), "stop": int(t), "events": [e]})
    items.sort(key=lambda x: x["start"])
    merged = []
    for it in items:
        if merged and it["start"] <= merged[-1]["stop"] + gap:
            merged[-1]["stop"] = max(merged[-1]["stop"], it["stop"])
            merged[-1]["events"].extend(it["events"])
        else:
            merged.append(it)
    out = []
    for w in merged:
        labels = []
        for e in sorted(w["events"], key=lambda x: x.get("clipStart") or 0):
            lb = e.get("alarmLabel") or e.get("alarmName") or "事件"
            if lb not in labels:
                labels.append(lb)
        w["labels"] = "+".join(labels)
        w["event_ids"] = [e["eventId"] for e in w["events"]]
        out.append(w)
    return out


def window_covered(start, stop):
    """Check whether an event window was already downloaded and file still exists."""
    con = db.connect()
    try:
        rows = con.execute(
            "SELECT w.id, w.recording_id, r.path FROM event_windows w LEFT JOIN recordings r ON r.id=w.recording_id "
            "WHERE w.start_ts <= ? AND w.end_ts >= ?", (start, stop - 1)).fetchall()
        for r in rows:
            if r["recording_id"] == -1:
                return True  # 已被自动保留策略清理，不再重复下载
            if r["recording_id"] and r["path"] and os.path.exists(r["path"]):
                return True
        return False
    finally:
        con.close()


def find_contained_recordings(start, stop):
    """找出时间区间被新窗口 [start, stop] 完全包含、且比新窗口更短的旧事件录像 id（用于新录像生成后替换旧录像）。"""
    con = db.connect()
    try:
        rows = con.execute(
            "SELECT w.recording_id AS rid, r.path AS path FROM event_windows w "
            "JOIN recordings r ON r.id=w.recording_id "
            "WHERE r.kind='event' AND w.start_ts >= ? AND w.end_ts <= ? "
            "AND (w.start_ts > ? OR w.end_ts < ?)",
            (start, stop, start, stop)).fetchall()
        out = []
        for r in rows:
            if r["rid"] and r["rid"] not in out and r["path"] and os.path.exists(r["path"]):
                out.append(r["rid"])
        return out
    finally:
        con.close()


def window_recently_attempted(start, stop, hours=6):
    con = db.connect()
    try:
        cutoff = int(time.time()) - hours * 3600
        rows = con.execute(
            "SELECT params FROM tasks WHERE type='event' AND status IN ('queued','running','done','failed') AND created_at>=?",
            (cutoff,)).fetchall()
        for r in rows:
            try:
                p = json.loads(r["params"])
            except Exception:
                continue
            if int(p.get("start", -1)) == int(start) and int(p.get("stop", -1)) == int(stop):
                return True
        return False
    finally:
        con.close()


def enqueue_event_windows(cfg, sn, day, rows, enqueue_task, log=None):
    """Compute merged windows not yet downloaded; enqueue tasks. Returns count enqueued."""
    gap = int(cfg["events"].get("merge_gap", 15))
    windows = merge_windows(rows, gap)
    count = 0
    for w in windows:
        if window_covered(w["start"], w["stop"]):
            continue
        if window_recently_attempted(w["start"], w["stop"]):
            continue
        # skip windows fully in the future or empty
        replace_ids = find_contained_recordings(w["start"], w["stop"])
        params = {
            "kind": "event", "start": w["start"], "stop": w["stop"], "date": day,
            "sn": sn, "labels": w["labels"], "event_ids": w["event_ids"],
            "replace_ids": replace_ids,
        }
        st = config.ts_to_local(w["start"]).strftime("%H:%M:%S")
        en = config.ts_to_local(w["stop"]).strftime("%H:%M:%S")
        title = f"事件 {day} {st}-{en} {w['labels']}"
        enqueue_task("event", title, params)
        count += 1
    return count


def update_event_clip(day, sn, event_ids, clip_rel):
    """Write clip filename into events.json entries."""
    day_dir = os.path.join(config.dir_events(cfg_or_default()), sn, day)
    json_path = os.path.join(day_dir, "events.json")
    if not os.path.exists(json_path):
        return
    try:
        rows = json.load(open(json_path, encoding="utf-8"))
        for r in rows:
            if r.get("eventId") in event_ids:
                r["clip"] = clip_rel
        tmp = json_path + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
        os.replace(tmp, json_path)
    except Exception:
        pass


def cfg_or_default():
    return config.load_config()
