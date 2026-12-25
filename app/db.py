"""SQLite storage for tasks, recordings and event windows."""
import json, os, sqlite3, time
from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL,            -- event | range | scan | preview
  title TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',   -- queued|running|done|failed|cancelled
  progress REAL NOT NULL DEFAULT 0,
  message TEXT DEFAULT '',
  params TEXT DEFAULT '{}',
  result TEXT DEFAULT '{}',
  created_at INTEGER NOT NULL,
  started_at INTEGER,
  finished_at INTEGER
);
CREATE TABLE IF NOT EXISTS recordings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,            -- event | range | full
  title TEXT NOT NULL,
  path TEXT NOT NULL UNIQUE,
  rel_path TEXT NOT NULL,
  date TEXT NOT NULL,
  start_ts INTEGER,
  end_ts INTEGER,
  duration REAL DEFAULT 0,
  size INTEGER DEFAULT 0,
  width INTEGER DEFAULT 0,
  height INTEGER DEFAULT 0,
  codec TEXT DEFAULT '',
  events TEXT DEFAULT '[]',
  thumb TEXT DEFAULT '',
  preview TEXT DEFAULT '',
  source TEXT DEFAULT 'web',
  task_id INTEGER,
  missing INTEGER DEFAULT 0,
  locked INTEGER DEFAULT 0,
  note TEXT DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS event_windows (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  start_ts INTEGER NOT NULL,
  end_ts INTEGER NOT NULL,
  event_ids TEXT DEFAULT '[]',
  labels TEXT DEFAULT '',
  recording_id INTEGER,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
  k TEXT PRIMARY KEY,
  v TEXT
);
CREATE TABLE IF NOT EXISTS share_links (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  token TEXT NOT NULL UNIQUE,
  scope TEXT NOT NULL,
  target TEXT DEFAULT '{}',
  note TEXT DEFAULT '',
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  revoked INTEGER DEFAULT 0,
  visits INTEGER DEFAULT 0,
  last_visit_at INTEGER,
  code TEXT DEFAULT ''
);
"""


def connect():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH, timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=10000")
    return con


def init_db():
    con = connect()
    con.executescript(SCHEMA)
    # 兼容已有数据库：补齐新增列
    cols = {r["name"] for r in con.execute("PRAGMA table_info(recordings)").fetchall()}
    for col, ddl in (
        ("missing", "ALTER TABLE recordings ADD COLUMN missing INTEGER DEFAULT 0"),
        ("locked", "ALTER TABLE recordings ADD COLUMN locked INTEGER DEFAULT 0"),
        ("note", "ALTER TABLE recordings ADD COLUMN note TEXT DEFAULT ''"),
    ):
        if col not in cols:
            con.execute(ddl)
    scol = {r["name"] for r in con.execute("PRAGMA table_info(share_links)").fetchall()}
    if "code" not in scol:
        con.execute("ALTER TABLE share_links ADD COLUMN code TEXT DEFAULT ''")
    con.commit()
    # mark interrupted running tasks from previous process
    con.execute("UPDATE tasks SET status='failed', message='服务重启中断', finished_at=? WHERE status='running'", (int(time.time()),))
    # 事件扫描不再作为任务历史保留（状态单独显示）
    con.execute("DELETE FROM tasks WHERE type='scan' AND status IN ('done','failed','cancelled','queued')")
    con.commit()
    con.close()


def row_to_dict(r):
    if r is None:
        return None
    d = dict(r)
    for k in ("params", "result", "events"):
        if k in d and isinstance(d[k], str):
            try:
                d[k] = json.loads(d[k])
            except Exception:
                pass
    return d


def get_meta(k, default=None):
    con = connect()
    try:
        r = con.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return r["v"] if r else default
    finally:
        con.close()


def set_meta(k, v):
    con = connect()
    try:
        con.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))
        con.commit()
    finally:
        con.close()
