"""HMAC-signed read-only share tokens with per-link management (DB backed)."""
import base64
import hashlib
import hmac
import json
import time
from . import config, db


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


def _verify_signature(cfg, token: str):
    try:
        body, sig = token.split(".", 1)
        want = _b64u(hmac.new(_secret(cfg), body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, want):
            return None
        data = json.loads(_unb64u(body).decode("utf-8"))
        if not isinstance(data, dict) or data.get("scope") not in ("recording", "library"):
            return None
        return data
    except Exception:
        return None


def _expired(expires_at, now=None) -> bool:
    """expires_at == 0 表示永久有效。"""
    try:
        exp = int(expires_at or 0)
    except Exception:
        exp = 0
    if exp <= 0:
        return False
    return exp < int(now if now is not None else time.time())


def parse_token(cfg, token: str):
    """校验签名与有效期；带 jti 的链接以数据库记录为准（支持改期/单独取消）。"""
    data = _verify_signature(cfg, token)
    if not data:
        return None
    now = int(time.time())
    jti = data.get("jti")
    if jti:
        con = db.connect()
        try:
            row = con.execute("SELECT * FROM share_links WHERE id=?", (int(jti),)).fetchone()
        finally:
            con.close()
        if not row or int(row["revoked"] or 0) or _expired(row["expires_at"], now):
            return None
        data["exp"] = int(row["expires_at"] or 0)
        data["code"] = (row["code"] or "").strip()
        return data
    if _expired(data.get("exp"), now):
        return None
    data["code"] = data.get("code") or ""
    return data


def _target(payload):
    t = {}
    if payload.get("scope") == "recording":
        t["rid"] = payload.get("rid")
    else:
        t["rids"] = payload.get("rids") or []
        for k in ("date_from", "date_to", "kind", "labels"):
            if payload.get(k):
                t[k] = payload[k]
    return t


def create_link(cfg, payload: dict, expires_at: int, note: str = "", code: str = "") -> tuple:
    """创建分享链接并写入 DB，返回 (id, token)。expires_at=0 表示永久有效。"""
    now = int(time.time())
    con = db.connect()
    try:
        cur = con.execute(
            "INSERT INTO share_links(token,scope,target,note,created_at,expires_at,revoked,code) "
            "VALUES(?,?,?,?,?,?,0,?)",
            ("", payload.get("scope") or "recording",
             json.dumps(_target(payload), ensure_ascii=False), note[:120], now,
             int(expires_at or 0), (code or "").strip()[:8]))
        jid = cur.lastrowid
        p = dict(payload)
        p["jti"] = jid
        p["exp"] = int(expires_at)
        token = create_token(cfg, p)
        con.execute("UPDATE share_links SET token=? WHERE id=?", (token, jid))
        con.commit()
        return jid, token
    finally:
        con.close()


def allows_recording(tok: dict, rid: int) -> bool:
    if tok.get("scope") == "recording":
        return int(tok.get("rid") or -1) == int(rid)
    if tok.get("scope") == "library":
        rids = tok.get("rids")
        if rids is None:
            return True
        return int(rid) in [int(x) for x in rids]
    return False


def touch_visit(jti, count=True):
    try:
        jid = int(jti)
    except Exception:
        return
    con = db.connect()
    try:
        if count:
            con.execute("UPDATE share_links SET visits=COALESCE(visits,0)+1, last_visit_at=? WHERE id=?",
                        (int(time.time()), jid))
        else:
            con.execute("UPDATE share_links SET last_visit_at=? WHERE id=?", (int(time.time()), jid))
        con.commit()
    finally:
        con.close()


def list_links():
    con = db.connect()
    try:
        rows = con.execute("SELECT * FROM share_links ORDER BY id DESC LIMIT 200").fetchall()
    finally:
        con.close()
    out = []
    now = int(time.time())
    for r in rows:
        d = dict(r)
        try:
            d["target"] = json.loads(d.get("target") or "{}")
        except Exception:
            d["target"] = {}
        d["expired"] = _expired(d.get("expires_at"), now)
        d["permanent"] = int(d.get("expires_at") or 0) <= 0
        d["active"] = bool(not int(d.get("revoked") or 0) and not d["expired"])
        d["code"] = (d.get("code") or "").strip()
        d.pop("token", None)
        out.append(d)
    return out


def get_link_with_token(lid: int):
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM share_links WHERE id=?", (lid,)).fetchone()
    finally:
        con.close()
    return dict(r) if r else None


def update_link(lid: int, expires_at=None, revoked=None, note=None):
    sets, args = [], []
    if expires_at is not None:
        sets.append("expires_at=?")
        args.append(int(expires_at))
    if revoked is not None:
        sets.append("revoked=?")
        args.append(1 if revoked else 0)
    if note is not None:
        sets.append("note=?")
        args.append(str(note)[:120])
    if not sets:
        return False
    con = db.connect()
    try:
        cur = con.execute("UPDATE share_links SET " + ", ".join(sets) + " WHERE id=?", args + [lid])
        con.commit()
        return cur.rowcount > 0
    finally:
        con.close()


def delete_link(lid: int):
    con = db.connect()
    try:
        cur = con.execute("DELETE FROM share_links WHERE id=?", (lid,))
        con.commit()
        return cur.rowcount > 0
    finally:
        con.close()


def revoke_all():
    con = db.connect()
    try:
        cur = con.execute("UPDATE share_links SET revoked=1 WHERE revoked=0")
        con.commit()
        return cur.rowcount
    finally:
        con.close()


def delete_all():
    con = db.connect()
    try:
        cur = con.execute("DELETE FROM share_links")
        con.commit()
        return cur.rowcount
    finally:
        con.close()
