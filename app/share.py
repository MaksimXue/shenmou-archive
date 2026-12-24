"""HMAC-signed read-only share tokens (no platform password required)."""
import base64
import hashlib
import hmac
import json
import time
from . import config


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * ((4 - len(s) % 4) % 4))


def _secret(cfg) -> bytes:
    auth = cfg.get("auth") or {}
    s = auth.get("session_secret") or auth.get("password_hash") or ""
    if not s:
        s = hashlib.sha256(("share:" + config.DATA_DIR).encode("utf-8")).hexdigest()
    epoch = str(int(auth.get("share_epoch") or 0))
    return (s + ":" + epoch).encode("utf-8")


def create_token(cfg, payload: dict) -> str:
    p = dict(payload)
    p["iat"] = int(time.time())
    body = _b64u(json.dumps(p, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    sig = _b64u(hmac.new(_secret(cfg), body.encode("ascii"), hashlib.sha256).digest())
    return body + "." + sig


def parse_token(cfg, token: str):
    try:
        body, sig = token.split(".", 1)
        want = _b64u(hmac.new(_secret(cfg), body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, want):
            return None
        data = json.loads(_unb64u(body).decode("utf-8"))
        if not isinstance(data, dict) or int(data.get("exp") or 0) < int(time.time()):
            return None
        if data.get("scope") not in ("recording", "library"):
            return None
        return data
    except Exception:
        return None


def allows_recording(tok: dict, rid: int) -> bool:
    if tok.get("scope") == "recording":
        return int(tok.get("rid") or -1) == int(rid)
    if tok.get("scope") == "library":
        rids = tok.get("rids")
        if rids is None:
            return True
        return int(rid) in [int(x) for x in rids]
    return False
