"""Minimal client for the Shenmou (CINMOORE) cloud REST API used by the official PC client."""
import base64, hashlib, hmac, json, os, random, string, time, gzip
import requests

BASE = "https://api-cn.superacme.com"
APP_KEY = "1TMW8p9D"
APP_SECRET = "843aa8e1569a605416b283c80e3c24d7"
UA = "Mozilla/5.0"

def _date_header():
    return time.strftime("%a,%d %m %Y %H:%M:%S GMT", time.gmtime())

def _nonce(n=64):
    return "".join(random.choice(string.ascii_letters) for _ in range(n))

def build_headers(method, path, body_bytes, token=None, extra=None):
    accept = "application/json; charset=utf-8"
    ctype = "application/json"
    md5b64 = base64.b64encode(hashlib.md5(body_bytes).digest()).decode()
    ts = str(int(time.time() * 1000))
    nonce = _nonce()
    date = _date_header()
    sts = "\n".join([method.upper(), accept, md5b64, ctype, date, f"X-Ca-nonce:{nonce}", path])
    sig = base64.b64encode(hmac.new(APP_SECRET.encode(), sts.encode("utf-8"), hashlib.sha256).digest()).decode()
    headers = {
        "clientType": "PC",
        "HOST": "api-cn.superacme.com",
        "Accept": accept,
        "utdId": "UnknowUtdId",
        "utdName": "LAPTOP-DQKQ39BF",
        "appKey": APP_KEY,
        "nonce": nonce,
        "timeStamp": ts,
        "Content-Type": ctype,
        "timeZone": "8",
        "timeZoneName": "Asia/Hong_Kong",
        "Date": date,
        "X-Ca-key": APP_KEY,
        "X-Ca-timestamp": ts,
        "X-Ca-signature-method": "HmacSHA256",
        "X-Ca-nonce": nonce,
        "X-Ca-Signature-Headers": "X-Ca-nonce",
        "Content-Md5": md5b64,
        "X-Ca-Signature": sig,
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "zh-CN,en,*",
        "User-Agent": UA,
        "Connection": "keep-alive",
    }
    if token:
        headers["token"] = token
    if extra:
        headers.update(extra)
    return headers

class SmClient:
    def __init__(self, token=None):
        self.token = token
        self.session = requests.Session()

    def raw(self, method, path, body=None, token=None, extra=None, timeout=30):
        if body is None:
            body_bytes = b"{}"
        elif isinstance(body, (bytes, bytearray)):
            body_bytes = bytes(body)
        else:
            body_bytes = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        headers = build_headers(method, path, body_bytes, token=token or self.token, extra=extra)
        url = path if path.startswith("http") else BASE + path
        r = self.session.request(method, url, data=body_bytes, headers=headers, timeout=timeout)
        content = r.content
        if r.headers.get("Content-Encoding") == "gzip":
            try:
                content = gzip.decompress(content)
            except Exception:
                pass
        try:
            data = json.loads(content.decode("utf-8"))
        except Exception:
            data = content
        return r.status_code, r.headers, data

    def signin(self, username, password_md5):
        body = {"password": password_md5, "username": username}
        st, hdr, data = self.raw("POST", "/account/user/signin", body, token=None)
        if isinstance(data, dict) and data.get("code") == 0:
            self.token = data["data"]["accessToken"]
            self.refresh_token = data["data"].get("refreshToken")
        return st, data

if __name__ == "__main__":
    import sys
    c = SmClient()
    st, data = c.signin(sys.argv[1], sys.argv[2])
    print("status", st, "code", data.get("code") if isinstance(data, dict) else data)
    if isinstance(data, dict) and data.get("code") == 0:
        print("token_ok", True, "expire", data["data"].get("expire"))
