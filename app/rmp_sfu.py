"""RMP SFU signaling helpers (publish for device + subscribe for app)."""
import base64, json, os, random, string, time, uuid
import requests
from urllib.parse import quote

def _rand(n=1, alphabet=string.ascii_lowercase + string.ascii_uppercase):
    return "".join(random.choice(alphabet) for _ in range(n))

def _key():
    return base64.b64encode(os.urandom(30)).decode().rstrip("=")


class RmpSfu:
    def __init__(self, sm, product_key, device_name):
        self.sm = sm
        self.pk = product_key
        self.sn = device_name
        self.sfu = None
        self.isp = "unicom"

    def fetch_sfu(self, session, start, stop, media_session=True):
        param = {
            "app": "vod", "clientType": "app", "cmd": "subscribe", "deviceName": self.sn,
            "isp": 1, "mediaSession": session, "mode": "query", "privilege": "all",
            "productKey": self.pk, "rmpOs": "windows_win10",
            "rmpSdk": "1.3.3-release#20260827_1110@abe31488", "serverType": "sfu",
            "startTime": start, "stopTime": stop, "stream": self.sn, "tid": 1,
        }
        st, h, d = self.sm.raw("POST", "/iotlink-load-dispatcher/api/v1/iotlink/app/dispatcher/load/getSmmServerInfo", {"param": param})
        if not isinstance(d, dict) or d.get("code") != 0:
            raise RuntimeError(f"getSmmServerInfo failed: {st} {str(d)[:300]}")
        data = d["data"]
        srv = (data.get("servers") or [])[0]
        ip = srv.get("ip") or srv.get("domain")
        if srv.get("pubIsp", {}).get("type"):
            self.isp = srv["pubIsp"]["type"]
        self.sfu = {"ip": ip, "raw": srv, "config": data.get("config")}
        return self.sfu

    def _url(self, session, cmd, start, stop):
        base = f"https://{self.sfu['ip']}"
        stream = f"{self.sn}_{session}"
        return (f"{base}/sfu-api/v1/webrtc?app=vod&stream={stream}&cmd={cmd}"
                f"&mediasession={session}&starttime={start}&stoptime={stop}")

    def publish_offer(self, session, start, stop):
        now_ms = int(time.time() * 1000)
        sess_id = random.randint(1000, 99999)
        aud_ssrc = random.randint(100000000, 999999999)
        vid_ssrc = random.randint(100000000, 999999999)
        ufrag = _rand(5)
        pwd = _rand(10)
        aes = _key()
        cname = _rand(16, string.ascii_letters + string.digits + "+/")
        cand_ip = "192.168.1.100"
        cand_port = random.randint(30000, 60000)
        audio_pt = 98
        video_pt = 123
        sdp = "\r\n".join([
            "v=0", f"o=- {sess_id} 2 IN IP4 127.0.0.1", "s=-", "t=0 0",
            "a=group:BUNDLE 0 1", "a=msid-semantic:Acmetream",
            f"m=audio 9 UDP/TLS/RTP/SAVPF {audio_pt} 99 100", "c=IN IP4 127.0.0.1",
            f"a=candidate:0 1 udp 2130706431 {cand_ip} {cand_port} typ host",
            "a=msid:AcmeStream Audio", f"a=ssrc-group:FID {aud_ssrc} {aud_ssrc+1}",
            f"a=ssrc:{aud_ssrc} cname:{cname}", f"a=ssrc:{aud_ssrc} msid:AcmeStream Audio",
            f"a=ssrc:{aud_ssrc} mslabel:AcmeStream", f"a=ssrc:{aud_ssrc} label:Audio",
            f"a=ssrc:{aud_ssrc+1} cname:{cname}", f"a=ssrc:{aud_ssrc+1} msid:AcmeStream Audio",
            f"a=ssrc:{aud_ssrc+1} mslabel:AcmeStream", f"a=ssrc:{aud_ssrc+1} label:Audio",
            "a=rtcp:9 IN IP4 0.0.0.0", f"a=ice-ufrag:{ufrag}", f"a=ice-pwd:{pwd}",
            "a=ice-options:trickle aggressive quick-ice",
            f"a=frame_crypto:1 AES_CM_128_HMAC_SHA1_80 inline:{aes} len:0",
            "a=extmap:2 http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01",
            "a=extmap:3 http://www.webrtc.org/experiments/rtp-hdrext/abs-capture-time",
            "a=extmap:4 urn:3gpp:video-orientation", "a=setup:passive", "a=mid:0",
            "a=sendrecv", "a=rtcp-mux", "a=rtcp-rsize",
            f"a=rtpmap:{audio_pt} mpeg4-generic/16000",
            f"a=fmtp:{audio_pt} config=1408;constantDuration=1024;indexDeltaLength=0;indexLength=0;mode=AAC-hbr;profile-level-id=16;sizeLength=13;streamtype=5;",
            f"a=rtpmap:{audio_pt+1} rtx/16000", f"a=fmtp:{audio_pt+1} apt={audio_pt}",
            f"a=rtcp-fb:{audio_pt} nack", f"a=rtcp-fb:{audio_pt} dwnb2", f"a=rtcp-fb:{audio_pt} transport-cc",
            f"m=video 9 UDP/TLS/RTP/SAVPF {video_pt} {video_pt+1} 127", "c=IN IP4 127.0.0.1",
            f"a=candidate:0 1 udp 2130706431 {cand_ip} {cand_port} typ host",
            "a=msid:AcmeStream1 Video", f"a=ssrc-group:FID {vid_ssrc} {vid_ssrc+1}",
            f"a=ssrc:{vid_ssrc} cname:{cname}", f"a=ssrc:{vid_ssrc} msid:AcmeStream1 Video",
            f"a=ssrc:{vid_ssrc} mslabel:AcmeStream1", f"a=ssrc:{vid_ssrc} label:Video",
            f"a=ssrc:{vid_ssrc+1} cname:{cname}", f"a=ssrc:{vid_ssrc+1} msid:AcmeStream1 Video",
            f"a=ssrc:{vid_ssrc+1} mslabel:AcmeStream1", f"a=ssrc:{vid_ssrc+1} label:Video",
            "a=rtcp:9 IN IP4 0.0.0.0", f"a=ice-ufrag:{ufrag}", f"a=ice-pwd:{pwd}",
            "a=ice-options:trickle aggressive quick-ice",
            f"a=frame_crypto:1 AES_CM_128_HMAC_SHA1_80 inline:{aes} len:40",
            "a=extmap:2 http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01",
            "a=extmap:3 http://www.webrtc.org/experiments/rtp-hdrext/abs-capture-time",
            "a=extmap:4 urn:3gpp:video-orientation", "a=setup:passive", "a=mid:1",
            "a=sendrecv", "a=rtcp-mux", "a=rtcp-rsize",
            f"a=rtpmap:{video_pt} H265/90000",
            f"a=fmtp:{video_pt} profile-space=0;profile-id=0;tier-flag=0;level-id=0;interop-constraints=000000000000",
            f"a=rtpmap:{video_pt+1} rtx/90000", f"a=fmtp:{video_pt+1} apt={video_pt}",
            f"a=rtcp-fb:{video_pt} nack", f"a=rtcp-fb:{video_pt} dwnb2", f"a=rtcp-fb:{video_pt} transport-cc",
            "",
        ])
        body = {
            "channels": None, "client_type": "device", "expiration": now_ms + 3600 * 1000,
            "feature": 1, "isp": self.isp, "kcp_mode": 1, "media_session": session,
            "privilege": "all", "rmp_proxy_sdp": 1, "sdp": sdp, "server_type": "sfu",
            "start_time": start, "stop_time": stop, "tid": 17,
            "token": os.urandom(32).hex(), "type": "offer", "ver": "1.0",
        }
        url = self._url(session, "publish", start, stop)
        r = requests.post(url, json=body, timeout=15, verify=False)
        resp = r.json()
        req_info = {"ufrag": ufrag, "pwd": pwd, "aes": aes, "cand_ip": cand_ip, "cand_port": cand_port,
                    "aud_ssrc": aud_ssrc, "vid_ssrc": vid_ssrc, "audio_pt": audio_pt, "video_pt": video_pt}
        return resp, req_info, url

    @staticmethod
    def parse_answer(ans_sdp):
        info = {}
        cands = []
        for ln in ans_sdp.splitlines():
            ln = ln.strip()
            if ln.startswith("a=ice-ufrag:"):
                info["ufrag"] = ln.split(":", 1)[1]
            elif ln.startswith("a=ice-pwd:"):
                info["pwd"] = ln.split(":", 1)[1]
            elif ln.startswith("a=frame_crypto:") or ln.startswith("a=crypto:"):
                for tok in ln.split():
                    if tok.startswith("inline:"):
                        info["srtp_key"] = tok.split("inline:", 1)[1].rstrip(";")
            elif ln.startswith("a=candidate:"):
                # a=candidate:udpcandidate 1 udp 230 IP PORT typ host [generation 0]
                parts = ln[len("a=candidate:"):].split()
                if len(parts) >= 6 and parts[2].lower() == "udp":
                    cands.append({"foundation": parts[0], "ip": parts[4], "port": int(parts[5])})
        info["udp_candidates"] = cands
        return info

    def build_sfu_lines(self, req_info, ans_info):
        cand = ans_info["udp_candidates"][0]
        sfu_req = "\r\n".join([
            "v=0",
            f"a=sv:G {req_info['vid_ssrc']} {req_info['vid_ssrc']+1}",
            f"a=sa:G {req_info['aud_ssrc']} {req_info['aud_ssrc']+1}",
            f"a=candi:0 1 udp 2130706431 {req_info['cand_ip']} {req_info['cand_port']} typ host",
            f"a=u:{req_info['ufrag']}", f"a=p:{req_info['pwd']}", "a=c:SFRAME",
            f"a=aes:{req_info['aes']}", "a=codec:H265 AAC",
            f"a=ptype:{req_info['video_pt']} {req_info['video_pt']+1} sendrecv {req_info['audio_pt']} {req_info['audio_pt']+1} sendrecv",
            "a=encrypt-opt:40 0 0 0", "a=quick-ice:1", "a=fec:0", "a=twcc:2", "a=time:3", "a=vori:4", "",
        ])
        sfu_res = "\r\n".join([
            "v=0", "a=sv:G 0 0", "a=sa:G 0 0",
            f"a=candi:udpcandidate 1 udp 230 {cand['ip']} {cand['port']} typ host generation 0",
            f"a=u:{ans_info['ufrag']}", f"a=p:{ans_info['pwd']}", "a=c:SFRAME",
            f"a=aes:{ans_info['srtp_key']}", "a=codec:H265 AAC",
            f"a=ptype:{req_info['video_pt']} {req_info['video_pt']+1} recvonly {req_info['audio_pt']} {req_info['audio_pt']+1} recvonly",
            "a=encrypt-opt:40 0 0 0", "a=quick-ice:1", "a=fec:0", "a=twcc:2", "a=time:3", "a=vori:4", "",
        ])
        return sfu_req, sfu_res

    def subscribe_offer(self, session, start, stop):
        now_ms = int(time.time() * 1000)
        sess_id = random.randint(1, 99999)
        ufrag = _rand(4)
        pwd = _key() + _rand(4)
        crypto_key = _key()
        sdp = "\r\n".join([
            "v=0", f"o=- {sess_id} 2 IN IP4 127.0.0.1", "s=-", "t=0 0",
            "a=group:BUNDLE 0 1", "a=extmap-allow-mixed", "a=msid-semantic: WMS",
            "m=audio 9 RTP/SAVPF 96 97", "c=IN IP4 0.0.0.0", "a=rtcp:9 IN IP4 0.0.0.0",
            f"a=ice-ufrag:{ufrag}", f"a=ice-pwd:{pwd}", "a=ice-options:trickle", "a=mid:0",
            "a=extmap:1 http://www.webrtc.org/experiments/rtp-hdrext/abs-capture-time",
            "a=extmap:2 http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01",
            "a=recvonly", "a=rtcp-mux",
            f"a=crypto:1 AES_CM_128_HMAC_SHA1_80 inline:{crypto_key}",
            "a=rtpmap:96 mpeg4-generic/16000", "a=rtcp-fb:96 transport-cc", "a=rtcp-fb:96 nack",
            "a=fmtp:96 config=1408;constantDuration=1024;indexDeltaLength=0;indexLength=0;mode=AAC-hbr;profile-level-id=16;sizeLength=13;streamtype=5",
            "a=rtpmap:97 rtx/16000", "a=fmtp:97 apt=96",
            "m=video 9 RTP/SAVPF 98 99", "c=IN IP4 0.0.0.0", "a=rtcp:9 IN IP4 0.0.0.0",
            f"a=ice-ufrag:{ufrag}", f"a=ice-pwd:{pwd}", "a=ice-options:trickle", "a=mid:1",
            "a=extmap:1 http://www.webrtc.org/experiments/rtp-hdrext/abs-capture-time",
            "a=extmap:2 http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01",
            "a=recvonly", "a=rtcp-mux",
            f"a=crypto:1 AES_CM_128_HMAC_SHA1_80 inline:{crypto_key}",
            "a=rtpmap:98 H265/90000", "a=rtcp-fb:98 nack", "a=rtcp-fb:98 transport-cc",
            "a=fmtp:98 profile-space=0;profile-id=0;tier-flag=0;level-id=0;interop-constraints=000000000000",
            "a=rtpmap:99 rtx/90000", "a=fmtp:99 apt=98", "",
        ])
        body = {
            "channels": [1], "client_type": "app", "expiration": now_ms + 3600 * 1000, "feature": 1,
            "isp": self.isp, "kcp_mode": 1, "media_session": session, "privilege": "all", "sdp": sdp,
            "server_type": "sfu", "start_time": start, "stop_time": stop, "tid": 18,
            "token": os.urandom(32).hex(), "type": "offer", "ver": "1.0",
        }
        url = self._url(session, "subscribe", start, stop)
        r = requests.post(url, json=body, timeout=15, verify=False)
        return r.json(), {"ufrag": ufrag, "pwd": pwd, "crypto_key": crypto_key}, url
