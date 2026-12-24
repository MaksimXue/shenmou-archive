"""Minimal MQTT 3.1.1 over TLS client for the RMP signaling broker (port 8889)."""
import json, os, random, socket, ssl, struct, time


def _enc_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("!H", len(b)) + b


def _enc_len(n: int) -> bytes:
    out = b""
    while True:
        b = n % 128
        n //= 128
        if n:
            b |= 0x80
        out += bytes([b])
        if not n:
            break
    return out


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        d = sock.recv(n - len(buf))
        if not d:
            raise ConnectionError("mqtt socket closed")
        buf += d
    return buf


def _read_packet(sock):
    b1 = _recv_exact(sock, 1)[0]
    mult, length = 1, 0
    while True:
        c = _recv_exact(sock, 1)[0]
        length += (c & 0x7F) * mult
        if not (c & 0x80):
            break
        mult *= 128
    body = _recv_exact(sock, length) if length else b""
    return b1, body


class RmpMqttClient:
    USER_TEMPLATE = "windows#win10#unknow#1.3.3-release#20260827_1110@abe31488#3124431403"

    def __init__(self, sm_client, product_key, device_name):
        self.sm = sm_client
        self.pk = product_key
        self.sn = device_name
        self.sock = None
        self.client_id = f"ACME_Super_App_{product_key}_{device_name}_" + "".join(
            random.choice("0123456789abcdef") for _ in range(32))

    # ---- topics ----
    @property
    def app_cmd(self):
        return f"/stream/{self.client_id}/app/rtc/cmd"

    @property
    def app_bin_cmd(self):
        return f"/stream/{self.client_id}/binary/app/rtc/cmd"

    @property
    def dev_cmd(self):
        return f"/stream/{self.pk}/{self.sn}/dev/rtc/cmd"

    @property
    def dev_bin_cmd(self):
        return f"/stream/{self.pk}/{self.sn}/binary/dev/rtc/cmd"

    @property
    def dev_status(self):
        return f"/stream/{self.pk}/{self.sn}/device/status"

    def connect(self, timeout=10):
        body = {"deviceName": self.sn, "productKey": self.pk, "rmpOs": "windows_win10",
                "rmpSdk": "1.3.3-release#20260827_1110@abe31488"}
        st, h, d = self.sm.raw("POST",
            "/iotlink-load-dispatcher/api/v1/iotlink/app/dispatcher/load/getServerInfo", body)
        if not isinstance(d, dict) or d.get("code") != 0:
            raise RuntimeError(f"getServerInfo failed: {st} {str(d)[:200]}")
        data = d["data"]
        host, port, token = data["serverIp"], int(data["serverSPort"]), data["token"]
        ctx = ssl.create_default_context()
        # Broker presents a self-signed certificate (observed); skip CA verification, traffic is still TLS.
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        sock = socket.create_connection((host, port), timeout=timeout)
        self.sock = ctx.wrap_socket(sock, server_hostname=host)
        self.sock.settimeout(timeout)
        vh = b"\x00\x04MQTT\x04" + bytes([0xC2]) + struct.pack("!H", 60)  # clean session + user + pass
        pl = _enc_str(self.client_id) + _enc_str(self.USER_TEMPLATE) + _enc_str(token)
        self.sock.sendall(b"\x10" + _enc_len(len(vh) + len(pl)) + vh + pl)
        b1, body = _read_packet(self.sock)
        if (b1 >> 4) != 2 or len(body) < 2 or body[1] != 0:
            raise RuntimeError(f"MQTT CONNACK failed: {(b1, body).hex() if isinstance(body, bytes) else body}")
        return True

    def subscribe(self, topics):
        pid = random.randint(1, 65000)
        body = struct.pack("!H", pid) + b"".join(_enc_str(t) + b"\x00" for t in topics)
        self.sock.sendall(b"\x82" + _enc_len(len(body)) + body)
        b1, resp = _read_packet(self.sock)
        if (b1 >> 4) != 9 or resp[:2] != struct.pack("!H", pid):
            raise RuntimeError(f"SUBACK error: {b1:02x} {resp[:8].hex()}")
        return list(resp[2:])

    def publish(self, topic, payload, qos=0):
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        elif isinstance(payload, str):
            payload = payload.encode("utf-8")
        if qos == 0:
            body = _enc_str(topic) + payload
            self.sock.sendall(b"\x30" + _enc_len(len(body)) + body)
            return None
        pid = random.randint(1, 65000)
        body = _enc_str(topic) + struct.pack("!H", pid) + payload
        self.sock.sendall(bytes([0x30 | (qos << 1)]) + _enc_len(len(body)) + body)
        b1, resp = _read_packet(self.sock)
        if (b1 >> 4) == 4 and resp[:2] == struct.pack("!H", pid):
            return True
        return False

    def poll(self, timeout=0.5):
        """Return list of (topic, payload_bytes) for messages received within timeout."""
        msgs = []
        end = time.time() + timeout
        while time.time() < end:
            self.sock.settimeout(max(0.05, end - time.time()))
            try:
                b1, body = _read_packet(self.sock)
            except (socket.timeout, TimeoutError):
                break
            mtype = b1 >> 4
            if mtype == 3:  # PUBLISH
                tl = struct.unpack("!H", body[:2])[0]
                topic = body[2:2 + tl].decode("utf-8", "replace")
                payload = body[2 + tl:]
                msgs.append((topic, payload))
            elif mtype == 6:  # PUBREL -> PUBCOMP
                self.sock.sendall(b"\x70\x02" + body[:2])
            elif mtype == 13:  # PINGRESP
                pass
        return msgs

    def close(self):
        if self.sock:
            try:
                self.sock.sendall(b"\xe0\x00")
                self.sock.close()
            except Exception:
                pass
            self.sock = None


if __name__ == "__main__":
    # 本地自测：SM_TOKEN=... SM_PRODUCT_KEY=<productKey> SM_DEVICE=<deviceName> python rmp_mqtt.py
    tf = "reverse/capture/session.json"
    tok = json.load(open(tf, encoding="utf-8"))["token"] if os.path.exists(tf) else os.environ.get("SM_TOKEN")
    pk = (os.environ.get("SM_PRODUCT_KEY") or "").strip()
    sn = (os.environ.get("SM_DEVICE") or "").strip()
    if not (tok and pk and sn):
        raise SystemExit("请先设置 SM_TOKEN（或 session.json）、SM_PRODUCT_KEY、SM_DEVICE 环境变量")
    c = RmpMqttClient(SmClient(tok), pk, sn)
    c.connect()
    print("connected client_id_suffix", c.client_id[-8:])
    print("suback", c.subscribe([c.app_cmd, c.app_bin_cmd, c.dev_status]))
    # loopback self-test on our own app topic (no device involvement)
    ack = c.publish(c.app_cmd, {"type": "selftest", "ts": int(time.time())}, qos=1)
    print("publish qos1 ack:", ack)
    got = c.poll(2.0)
    print("received", [(t[-30:], p[:80]) for t, p in got])
    c.close()
