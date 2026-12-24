"""Streaming RMP VOD downloader: TF-card recording range -> H265/AAC -> MP4.

Based on reverse-engineered kcp_tun protocol (see project FINDINGS.md section 6).
Designed for long continuous ranges (full-day): frames/audio are written to disk
incrementally, only the current frame is buffered in memory.
"""
import json, os, socket, struct, subprocess, sys, time, uuid, zlib, hmac, hashlib
import urllib3
urllib3.disable_warnings()
from .sm_client import SmClient
from .rmp_sfu import RmpSfu
from .rmp_mqtt import RmpMqttClient


class DownloadCancelled(Exception):
    pass


# ---------------- STUN ----------------
def _stun_attr(t, v):
    return struct.pack("!HH", t, len(v)) + v


def _stun_pad(b):
    return b + b"\x00" * ((4 - len(b) % 4) % 4)


def build_stun_binding(local_ufrag, remote_ufrag, remote_pwd, txn=None):
    txn = txn or os.urandom(12)
    attrs = b""
    attrs += _stun_attr(0x0006, _stun_pad(f"{remote_ufrag}:{local_ufrag}".encode()))
    attrs += _stun_attr(0x0024, struct.pack("!I", 1862270975))
    attrs += _stun_attr(0x802A, os.urandom(8))
    attrs += _stun_attr(0x0025, b"")
    hdr2 = struct.pack("!HHI", 0x0001, len(attrs) + 24, 0x2112A442) + txn
    mi = hmac.new(remote_pwd.encode(), hdr2 + attrs, hashlib.sha1).digest()
    attrs += _stun_attr(0x0008, mi)
    hdr3 = struct.pack("!HHI", 0x0001, len(attrs) + 8, 0x2112A442) + txn
    fp = (zlib.crc32(hdr3 + attrs) & 0xFFFFFFFF) ^ 0x5354554E
    attrs += _stun_attr(0x8028, struct.pack("!I", fp))
    return struct.pack("!HHI", 0x0001, len(attrs), 0x2112A442) + txn + attrs, txn


# ---------------- KCP tunnel ----------------
def encode_varint(v):
    v &= 0xFFFFFFFF
    if v < 0x40:
        return bytes([v])
    if v < 0x4000:
        return bytes([0x40 | (v >> 8), v & 0xFF])
    if v < 0x40000000:
        return bytes([0x80 | ((v >> 24) & 0x3F), (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF])
    b = v.to_bytes(8, "big")
    return bytes([0xC0 | (b[0] & 0x3F)]) + b[1:]


def build_ack_ranges(seqs):
    seqs = sorted(seqs)
    out = bytearray()
    i = 0
    while i < len(seqs):
        j = i
        while j + 1 < len(seqs) and seqs[j + 1] == seqs[j] + 1:
            j += 1
        out += encode_varint((seqs[i] - 1) & 0xFFFFFFFF)
        out += encode_varint(j - i + 1)
        i = j + 1
    return bytes(out)


def kcp_checksum(hdr18):
    s = sum(struct.unpack("<9H", hdr18))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return (~s) & 0xFFFF


def build_kcp_packet(cmd, ts, base_minus1, wnd, payload=b""):
    h = struct.pack("<HBBBBHIIH", 9, 0, 0, cmd, 0, wnd, ts & 0xFFFFFFFF, base_minus1 & 0xFFFFFFFF, len(payload))
    return h + struct.pack("<H", kcp_checksum(h)) + payload


# ---------------- streaming message parser ----------------
class StreamSink:
    """Incrementally parses tunnel message stream; writes frames to files on the fly."""
    HDR_LEN = {1: 3, 2: 6, 3: 29, 4: 8, 5: 24, 6: 13}

    def __init__(self, vfile, afile):
        self.buf = bytearray()
        self.vfile = vfile
        self.afile = afile
        self.cur = None            # current video frame {fid,size,pts,key,buf}
        self.video_frames = 0
        self.video_bytes = 0
        self.audio_frames = 0
        self.audio_bytes = 0
        self.last_vpts = 0
        self.last_apts = -1
        self.pts_list = []
        self.keyframes = 0
        self.dropped_frames = 0
        self.signals = []
        self.complete = False
        self.bad = 0
        self.first_video_pts = None

    def _flush_frame(self):
        fr = self.cur
        if fr is None:
            return
        data = bytes(fr["buf"][:fr["size"]])
        self.vfile.write(data)
        self.video_frames += 1
        self.video_bytes += len(data)
        self.last_vpts = fr["pts"]
        if self.first_video_pts is None:
            self.first_video_pts = fr["pts"]
        if fr["key"]:
            self.keyframes += 1
        if len(self.pts_list) < 600:
            self.pts_list.append(fr["pts"])
        self.cur = None

    def _start_frame(self, fid, size, pts, key, payload):
        if self.cur is not None:
            self.dropped_frames += 1
        if size <= 0 or size > 16 * 1024 * 1024:
            self.cur = None
            return
        self.cur = {"fid": fid, "size": size, "pts": pts, "key": key, "buf": bytearray(payload)}
        if len(self.cur["buf"]) >= size:
            self._flush_frame()

    def _append_frame(self, fid, payload):
        fr = self.cur
        if fr is None or fr["fid"] != fid:
            return
        if len(fr["buf"]) < fr["size"]:
            fr["buf"] += payload
            if len(fr["buf"]) >= fr["size"]:
                self._flush_frame()

    def feed(self, data):
        self.buf += data
        while len(self.buf) >= 3:
            mid = self.buf[0]
            blen = self.buf[1] | (self.buf[2] << 8)
            hl = self.HDR_LEN.get(mid)
            if hl is None or blen < hl or blen > 8000:
                self.bad += 1
                del self.buf[:1]
                continue
            total = 3 + blen
            if len(self.buf) < total:
                break
            body = bytes(self.buf[3:total])
            del self.buf[:total]
            h = body[:hl]
            payload = body[hl:]
            if mid == 1:
                try:
                    sig = json.loads(payload.decode("utf-8", "ignore").rstrip("\x00"))
                except Exception:
                    sig = {"raw": payload.hex()}
                self.signals.append(sig)
                if isinstance(sig, dict) and sig.get("cmd") == 3:
                    self.complete = True
            elif mid == 3:
                fid = struct.unpack_from("<I", h, 4)[0]
                size = struct.unpack_from("<I", h, 9)[0]
                pts = struct.unpack_from("<I", h, 13)[0]
                key = h[2]
                self._start_frame(fid, size, pts, key, payload)
            elif mid == 4:
                fid = struct.unpack_from("<I", h, 4)[0]
                self._append_frame(fid, payload)
            elif mid == 2:
                pts = struct.unpack_from("<I", h, 2)[0]
                if pts == self.last_apts and len(payload) > 0:
                    pass  # duplicate audio frame retransmission
                else:
                    self.afile.write(payload)
                    self.audio_frames += 1
                    self.audio_bytes += len(payload)
                    self.last_apts = pts

    def finish(self):
        if self.cur is not None:
            self.dropped_frames += 1
            self.cur = None

    def median_delta(self):
        if len(self.pts_list) < 2:
            return 70
        ds = sorted(b - a for a, b in zip(self.pts_list, self.pts_list[1:]) if b > a)
        return ds[len(ds) // 2] if ds else 70


def mux_mp4(video_path, audio_path, out_path, fps_delta_ms=70, timeout=7200):
    fps_str = f"1000/{fps_delta_ms}" if fps_delta_ms > 0 else None
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    if os.path.exists(video_path) and os.path.getsize(video_path) > 0:
        cmd += ["-f", "hevc"]
        if fps_str:
            cmd += ["-framerate", fps_str]
        cmd += ["-i", video_path]
    else:
        return 1, "no video data"
    has_audio = audio_path and os.path.exists(audio_path) and os.path.getsize(audio_path) > 0
    if has_audio:
        cmd += ["-f", "aac", "-i", audio_path]
    cmd += ["-c", "copy", "-tag:v", "hvc1", "-movflags", "+faststart", out_path]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stderr or "")[-400:]
    except Exception as e:
        return 1, f"mux error: {e}"


def probe_media(path):
    """Return dict with duration,width,height,size or None."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,codec_name:format=duration,size",
             "-of", "json", path],
            capture_output=True, text=True, timeout=60)
        d = json.loads(r.stdout or "{}")
        st = (d.get("streams") or [{}])[0]
        fmt = d.get("format") or {}
        return {
            "width": st.get("width") or 0, "height": st.get("height") or 0,
            "codec": st.get("codec_name") or "", "duration": float(fmt.get("duration") or 0),
            "size": int(fmt.get("size") or os.path.getsize(path)),
        }
    except Exception:
        return None


def make_thumbnail(src, dst, scale=320):
    try:
        r = subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", "0.5", "-i", src,
             "-frames:v", "1", "-vf", f"scale={scale}:-2", dst],
            capture_output=True, text=True, timeout=60)
        if r.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 500:
            return True
        # retry from 0
        r = subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", src,
             "-frames:v", "1", "-vf", f"scale={scale}:-2", dst],
            capture_output=True, text=True, timeout=60)
        return r.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 500
    except Exception:
        return False


def transcode_preview(src, dst, height=720, timeout=3600):
    """Create browser-friendly H.264/AAC preview (720p)."""
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", src,
           "-vf", f"scale=-2:{height}", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "28", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
           "-movflags", "+faststart", dst]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 500, (r.stderr or "")[-300:]
    except Exception as e:
        return False, str(e)


def download_range(token, device_name, product_key, start, stop, out_prefix,
                   speed=2, idle_done=8.0, max_wait=None,
                   progress_cb=None, cancel_cb=None, log_cb=None, keep_raw=False):
    """Download [start, stop] (unix seconds) into <out_prefix>.mp4.

    Returns summary dict. Callbacks:
      progress_cb(info: dict) periodically
      cancel_cb() -> truthy to abort (raises DownloadCancelled, partial file finalized)
      log_cb(str)
    """
    def log(msg):
        if log_cb:
            try:
                log_cb(msg)
            except Exception:
                pass

    sm = SmClient(token)
    session = uuid.uuid4().hex
    t0 = time.time()
    expected = max(1, stop - start)
    if max_wait is None:
        max_wait = max(90.0, expected / max(1, speed) * 1.8 + 120.0)

    sfu = RmpSfu(sm, product_key, device_name)
    info = sfu.fetch_sfu(session, start, stop)
    log(f"sfu {info['ip']} isp {sfu.isp}")

    pub_resp, pub_req, _ = sfu.publish_offer(session, start, stop)
    if not isinstance(pub_resp, dict) or pub_resp.get("code") != 0:
        raise RuntimeError(f"publish failed: {str(pub_resp)[:200]}")
    pub_ans = sfu.parse_answer(pub_resp["sdp"])
    sfu_req, sfu_res = sfu.build_sfu_lines(pub_req, pub_ans)
    sub_resp, sub_req, _ = sfu.subscribe_offer(session, start, stop)
    if not isinstance(sub_resp, dict) or sub_resp.get("code") != 0:
        raise RuntimeError(f"subscribe failed: {str(sub_resp)[:200]}")
    sub_ans = sfu.parse_answer(sub_resp["sdp"])
    cand = sub_ans["udp_candidates"][0]

    mq = RmpMqttClient(sm, product_key, device_name)
    mq.connect()
    mq.subscribe([mq.app_cmd, mq.app_bin_cmd, mq.dev_status])
    push_ip = pub_ans["udp_candidates"][0]["ip"]
    push_url = (f"https://{push_ip}/sfu-api/v1/webrtc?app=vod&stream={device_name}_{session}"
                f"&cmd=publish&mediasession={session}&starttime={start}&stoptime={stop}&isp={sfu.isp}")
    start_payload = {
        "feature": "isp,kcp,proxy,zip", "id": "1", "messageType": "PLAY",
        "params": [
            {"name": "playType", "value": "0"}, {"name": "streamType", "value": "1"},
            {"name": "pushUrl", "value": push_url}, {"name": "sfuReq", "value": sfu_req},
            {"name": "sfuRes", "value": sfu_res}, {"name": "startTime", "value": str(int(start))},
            {"name": "stopTime", "value": str(int(stop))}, {"name": "seekTime", "value": "0"},
        ],
        "productKey": product_key, "senderClientId": mq.client_id,
        "senderClientType": 1, "sessionId": session,
    }
    mq.publish(mq.dev_bin_cmd, start_payload)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024 * 1024)
    except OSError:
        pass
    sock.bind(("0.0.0.0", 0))
    sock.settimeout(0.5)
    stun, _txn = build_stun_binding(sub_req["ufrag"], sub_ans["ufrag"], sub_ans["pwd"])
    sock.sendto(stun, (cand["ip"], cand["port"]))
    deadline = time.time() + 3.0
    while time.time() < deadline:
        try:
            sock.recvfrom(65535)
        except socket.timeout:
            continue
        break
    time.sleep(0.25)
    try:
        mq.poll(0.0)
    except Exception:
        pass
    if speed and speed > 1:
        mq.publish(mq.dev_cmd, {
            "id": "2", "messageType": "CMD",
            "params": [{"name": "cmdType", "value": "4"}, {"name": "speed", "value": str(speed)}],
            "productKey": product_key, "senderClientId": mq.client_id,
            "senderClientType": 1, "sessionId": session,
        })

    vpath = out_prefix + ".h265"
    apath = out_prefix + ".aac"
    mp4_path = out_prefix + ".mp4"
    os.makedirs(os.path.dirname(os.path.abspath(out_prefix)) or ".", exist_ok=True)
    vfile = open(vpath, "wb")
    afile = open(apath, "wb")
    sink = StreamSink(vfile, afile)

    sock.setblocking(False)
    seen = set()
    segs = {}
    acked = set()
    next_seq = 0
    last_pkt = time.time()
    last_mq = 0.0
    last_ack_time = 0.0
    last_progress = 0.0
    hts = 0
    stats = {"pkts": 0, "data": 0, "acks": 0, "max_seq": -1}
    end = time.time() + max_wait
    cancelled = False

    def send_ack(seq_set):
        nonlocal last_ack_time
        if not seq_set:
            return
        payload = build_ack_ranges(seq_set)
        pkt = build_kcp_packet(0x52, hts, 0xFFFFFFFF, 512, payload)
        sock.sendto(pkt, (cand["ip"], cand["port"]))
        stats["acks"] += 1
        last_ack_time = time.time()

    try:
        while time.time() < end:
            now = time.time()
            if cancel_cb and cancel_cb():
                cancelled = True
                break
            if now - last_mq > 0.5:
                last_mq = now
                try:
                    mq.poll(0.0)
                except Exception:
                    pass
            got = False
            while True:
                try:
                    data, addr = sock.recvfrom(65535)
                except (BlockingIOError, socket.timeout, OSError):
                    break
                got = True
                stats["pkts"] += 1
                last_pkt = time.time()
                if len(data) >= 24 and data[0] == 9 and data[4] == 0x51:
                    seq = struct.unpack_from("<I", data, 20)[0]
                    hts = struct.unpack_from("<I", data, 8)[0]
                    if seq not in segs and seq >= next_seq:
                        segs[seq] = data[24:]
                        seen.add(seq)
                        stats["data"] += 1
                        if seq > stats["max_seq"]:
                            stats["max_seq"] = seq
                    else:
                        acked.discard(seq)
            while next_seq in segs:
                sink.feed(segs.pop(next_seq))
                next_seq += 1
            new_seqs = seen - acked
            if new_seqs:
                send_ack(new_seqs)
                acked |= new_seqs
            elif got and time.time() - last_ack_time > 0.4:
                send_ack(set(seen))
            if now - last_progress > 0.5:
                last_progress = now
                vfile.flush()
                afile.flush()
                if progress_cb:
                    pct = 0.0
                    if expected > 0 and sink.last_vpts:
                        pct = min(0.99, sink.last_vpts / (expected * 1000.0))
                    try:
                        progress_cb({
                            "pct": round(pct, 4), "video_frames": sink.video_frames,
                            "video_bytes": sink.video_bytes, "audio_bytes": sink.audio_bytes,
                            "last_pts_ms": sink.last_vpts, "expected_ms": expected * 1000,
                            "segs": next_seq, "elapsed": round(time.time() - t0, 1),
                            "complete": sink.complete,
                        })
                    except Exception:
                        pass
            if sink.complete and time.time() - last_pkt > 0.3:
                break
            if time.time() - last_pkt > idle_done:
                log(f"idle timeout after {idle_done}s, pkts={stats['pkts']} segs={next_seq}")
                break
            if not got:
                time.sleep(0.002)
    finally:
        sink.finish()
        vfile.close()
        afile.close()
        try:
            mq.close()
        except Exception:
            pass
        try:
            sock.close()
        except Exception:
            pass

    if sink.video_frames == 0:
        for p in (vpath, apath):
            try:
                os.remove(p)
            except OSError:
                pass
        if cancelled:
            raise DownloadCancelled(json.dumps({"mp4": None, "cancelled": True, "video_frames": 0}))
        raise RuntimeError("设备未返回视频数据（该时段可能已被 TF 卡循环覆盖、超出保留范围，或设备离线）")
    delta = sink.median_delta()
    rc, err = mux_mp4(vpath, apath, mp4_path, delta)
    summary = {
        "mp4": mp4_path, "video_frames": sink.video_frames, "video_bytes": sink.video_bytes,
        "audio_frames": sink.audio_frames, "audio_bytes": sink.audio_bytes,
        "complete_signal": sink.complete, "cancelled": cancelled,
        "dropped_frames": sink.dropped_frames, "keyframes": sink.keyframes,
        "bad_msgs": sink.bad, "segments": next_seq, "stats": stats,
        "elapsed": round(time.time() - t0, 1), "fps_delta_ms": delta,
        "mux_rc": rc, "mux_err": err,
        "video_size": os.path.getsize(mp4_path) if os.path.exists(mp4_path) else 0,
        "last_pts_ms": sink.last_vpts,
    }
    if not keep_raw:
        for p in (vpath, apath):
            try:
                os.remove(p)
            except OSError:
                pass
    if cancelled:
        raise DownloadCancelled(json.dumps(summary))
    if rc != 0 or not os.path.exists(mp4_path) or os.path.getsize(mp4_path) < 1000:
        raise RuntimeError(f"mux failed rc={rc} err={err} summary={summary}")
    return summary
