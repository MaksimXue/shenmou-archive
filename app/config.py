"""Configuration & paths for the Shenmou Archive service."""
import datetime, hashlib, hmac, json, os, threading

TZ8 = datetime.timezone(datetime.timedelta(hours=8))
DATA_DIR = os.environ.get("DATA_DIR") or "/data"
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
DB_PATH = os.path.join(DATA_DIR, "archive.db")
_lock = threading.Lock()

DEFAULT_CONFIG = {
    "device_sn": os.environ.get("SM_DEVICE") or "",
    "product_key": os.environ.get("SM_PRODUCT_KEY") or "",
    "account": {"user": "", "pass_md5": ""},
    "service": {"enabled": True},
    "push": {"token": "", "channel": "wechat", "base_url": "", "notify_recording": True,
             "notify_failure": True, "notify_disk_warning": True},
    "auth": {"password_hash": "", "salt": "", "session_secret": "", "share_epoch": 0},
    "events": {
        "enabled": True,
        "interval_min": 5,
        "lookback_days": 2,
        "pad_before": 1,
        "pad_after": 1,
        "merge_gap": 15,
    },
    "preview": {"auto_event": False},
    "retry": {"max_auto": 2},
    "retention": {"days": 0, "max_gb": 0},
    "speed": 2,
    "dirs": {"events": "events", "recordings": "recordings"},
}


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config():
    os.makedirs(DATA_DIR, exist_ok=True)
    with _lock:
        cfg = DEFAULT_CONFIG.copy()
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, encoding="utf-8") as f:
                    cfg = _merge(DEFAULT_CONFIG, json.load(f))
            except Exception:
                pass
        # 账号密码只保存在 config.json（网页“设置”页维护），不再读取 SM_USER/SM_PASSWORD 环境变量
        if not isinstance(cfg.get("account"), dict):
            cfg["account"] = {"user": "", "pass_md5": ""}
        if not isinstance(cfg.get("service"), dict):
            cfg["service"] = {"enabled": True}
        if not isinstance(cfg.get("push"), dict):
            cfg["push"] = dict(DEFAULT_CONFIG["push"])
        else:
            for k, v in DEFAULT_CONFIG["push"].items():
                cfg["push"].setdefault(k, v)
        if not isinstance(cfg.get("auth"), dict):
            cfg["auth"] = {"password_hash": "", "salt": "", "session_secret": "", "share_epoch": 0}
        else:
            cfg["auth"].setdefault("share_epoch", 0)
        if not isinstance(cfg.get("retention"), dict):
            cfg["retention"] = dict(DEFAULT_CONFIG["retention"])
        if not isinstance(cfg.get("preview"), dict):
            cfg["preview"] = dict(DEFAULT_CONFIG["preview"])
        if not isinstance(cfg.get("retry"), dict):
            cfg["retry"] = dict(DEFAULT_CONFIG["retry"])
        else:
            for k, v in DEFAULT_CONFIG["retry"].items():
                cfg["retry"].setdefault(k, v)
        return cfg


def save_config(cfg):
    os.makedirs(DATA_DIR, exist_ok=True)
    with _lock:
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)


def dir_events(cfg=None):
    cfg = cfg or load_config()
    return os.path.join(DATA_DIR, cfg["dirs"]["events"])


def dir_recordings(cfg=None):
    cfg = cfg or load_config()
    return os.path.join(DATA_DIR, cfg["dirs"]["recordings"])


def dir_tmp(cfg=None):
    return os.path.join(DATA_DIR, "tmp")


def dir_thumbs(cfg=None):
    return os.path.join(DATA_DIR, "thumbs")


def dir_previews(cfg=None):
    return os.path.join(DATA_DIR, "previews")


def ensure_dirs(cfg=None):
    for p in (dir_events(cfg), dir_recordings(cfg), dir_tmp(cfg), dir_thumbs(cfg), dir_previews(cfg)):
        os.makedirs(p, exist_ok=True)


def now_local():
    return datetime.datetime.now(TZ8)


def ts_to_local(ts):
    return datetime.datetime.fromtimestamp(ts, TZ8)


# ---------------- platform access password ----------------
def _pbkdf2(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120000).hex()


def set_auth_password(cfg, password):
    salt = os.urandom(16).hex()
    cfg["auth"] = {
        "password_hash": _pbkdf2(password, salt),
        "salt": salt,
        "session_secret": os.urandom(32).hex(),
    }


def verify_auth_password(cfg, password):
    auth = cfg.get("auth") or {}
    if not auth.get("password_hash"):
        return True
    calc = _pbkdf2(password or "", auth.get("salt") or "")
    return hmac.compare_digest(calc, auth["password_hash"])


def session_token(cfg):
    auth = cfg.get("auth") or {}
    if not auth.get("password_hash"):
        return ""
    return hmac.new((auth.get("session_secret") or "").encode("utf-8"),
                    auth["password_hash"].encode("utf-8"), hashlib.sha256).hexdigest()
