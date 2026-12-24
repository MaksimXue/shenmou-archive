"""Account/token management and device lookup."""
import json, os, threading, time
from . import config, db
from .sm_client import SmClient

_last_login = {"ts": 0, "token": None, "key": None}
_lock = threading.Lock()


def reset_login_cache():
    with _lock:
        _last_login.update({"ts": 0, "token": None, "key": None})


def _is_auth_error(st, data):
    if st in (401, 403):
        return True
    if isinstance(data, dict):
        code = data.get("code")
        msg = str(data.get("message") or data.get("msg") or "").lower()
        if code not in (0, None) and any(k in msg for k in ("token", "login", "auth", "登录", "过期", "失效", "unauth")):
            return True
        if code in (401, 403):
            return True
    return False


class AccountSession:
    def __init__(self, cfg=None):
        self.cfg = cfg or config.load_config()

    def credentials(self):
        acc = self.cfg.get("account") or {}
        return (acc.get("user") or "").strip(), (acc.get("pass_md5") or "").strip()

    def login(self, force=False):
        with _lock:
            now = time.time()
            user, pw = self.credentials()
            key = f"{user}:{pw}"
            if (not force and _last_login["token"] and _last_login["key"] == key
                    and now - _last_login["ts"] < 20 * 3600):
                return _last_login["token"]
            if not user and not pw:
                tok = os.environ.get("SM_TOKEN")
                if tok:
                    _last_login.update({"ts": now, "token": tok, "key": key})
                    return tok
                raise RuntimeError("未配置神眸账号密码：请在网页“设置 → 账号与设备”填写手机号和密码并保存")
            if not user:
                raise RuntimeError("未填写神眸账号（手机号），请在网页“设置 → 账号与设备”补全并保存")
            if not pw:
                raise RuntimeError("未填写神眸密码，请在网页“设置 → 账号与设备”补全并保存")
            c = SmClient()
            st, data = c.signin(user, pw)
            if not isinstance(data, dict) or data.get("code") != 0:
                raise RuntimeError(f"登录失败（账号或密码错误）: status={st} msg={str(data)[:150]}")
            _last_login.update({"ts": now, "token": c.token, "key": key,
                                "expire": (data.get("data") or {}).get("expire") or 0})
            db.set_meta("token", c.token)
            return c.token

    def token(self):
        return self.login(False)

    def relogin(self):
        return self.login(True)

    def get_device(self):
        """Return device dict from device list for configured SN."""
        sn = self.cfg["device_sn"]

        def call(client):
            st, h, d = client.raw("POST", "/user/api/v2/allGroupDeviceList", {})
            if not isinstance(d, dict) or d.get("code") != 0:
                return None, st, d
            for g in d.get("data", []) or []:
                for dev in g.get("deviceList", []) or []:
                    if dev.get("deviceName") == sn:
                        return dev, st, d
            # fallback: first device
            for g in d.get("data", []) or []:
                lst = g.get("deviceList") or []
                if lst:
                    return lst[0], st, d
            return None, st, d

        dev, st, d = self._call_with_relogin(call)
        if not dev:
            raise RuntimeError(f"未找到设备 {sn}: {str(d)[:150]}")
        return dev

    def _call_with_relogin(self, fn):
        tok = self.token()
        client = SmClient(tok)
        res = fn(client)
        # expect tuple ending with (st, data) or dict
        st, d = _extract_status_data(res)
        if _is_auth_error(st, d):
            tok = self.relogin()
            client = SmClient(tok)
            res = fn(client)
        return res


def _extract_status_data(res):
    if isinstance(res, tuple):
        if len(res) >= 2 and isinstance(res[-1], dict) and isinstance(res[-2], int):
            return res[-2], res[-1]
        if len(res) >= 3 and isinstance(res[1], int):
            return res[1], res[2]
        for x in reversed(res):
            if isinstance(x, int):
                return x, None
    return 200, res if isinstance(res, dict) else None


def test_device_with_credentials(user, pass_md5, sn):
    """直接用给定凭据登录并取设备信息（不读写登录缓存，用于设置页“测试连接”）。"""
    user = (user or "").strip()
    pass_md5 = (pass_md5 or "").strip()
    if not user or not pass_md5:
        raise RuntimeError("请先填写账号（手机号）和密码")
    c = SmClient()
    st, data = c.signin(user, pass_md5)
    if not isinstance(data, dict) or data.get("code") != 0:
        raise RuntimeError(f"登录失败（账号或密码错误）: status={st} msg={str(data)[:150]}")
    st, h, d = c.raw("POST", "/user/api/v2/allGroupDeviceList", {})
    if not isinstance(d, dict) or d.get("code") != 0:
        raise RuntimeError(f"获取设备列表失败: {st} {str(d)[:150]}")
    devices = []
    for g in d.get("data", []) or []:
        devices.extend(g.get("deviceList") or [])
    for dev in devices:
        if dev.get("deviceName") == sn:
            return dev
    if devices:
        return devices[0]
    raise RuntimeError("登录成功，但账号下没有设备")


def call_api(fn):
    """Helper: run fn(SmClient) with auto re-login on auth failure. fn should return
    something where the last element is (status:int, data:dict) or dict with code."""
    sess = AccountSession()
    tok = sess.token()
    res = fn(SmClient(tok))
    st, d = _extract_status_data(res)
    if _is_auth_error(st, d):
        tok = sess.relogin()
        res = fn(SmClient(tok))
    return res
