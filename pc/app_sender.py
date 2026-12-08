"""Gửi nhịp tim/nhịp thở THỬ NGHIỆM lên máy chủ app VieGrand, ở luồng nền.

Khoá lấy từ biến môi trường ALERT_API_KEY hoặc "alert_key" trong config.json của ViegrandROI. Không in, không commit.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

URL = "https://vgsvthm.vercel.app/api/alert/vitals"
EVERY = 4.0


def load_key(config=None):
    key = os.environ.get("ALERT_API_KEY", "").strip()
    if not key and config:
        with open(config, encoding="utf-8-sig") as f:
            key = str(json.load(f).get("alert_key", "")).strip()
    return key


def payload(device_id, s, moving):
    """s: trạng thái màn camera (xem camera_vitals.real_state / demo_state)."""
    num = lambda v: None if v is None else round(float(v), 1)
    return {"device_id": device_id,
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "heart_bpm": num(s["heart"]), "heart_quality": "peak" if s["heart_ok"] else "weak",
            "breath_bpm": num(s["breath"]), "breath_quality": "peak" if s["breath_ok"] else "weak",
            "moving": bool(moving), "source": "wifi_csi_experimental", "simulated": bool(s["demo"])}


class Sender:
    def __init__(self, key, url=URL, every=EVERY):
        self.key, self.url, self.every = key, url, every
        self.next = 0.0
        self.busy = None
        self.status = ""

    def offer(self, body):
        """Gọi mỗi khung hình; tự giãn nhịp và không bao giờ chặn."""
        now = time.monotonic()
        if now < self.next or (self.busy and self.busy.is_alive()):
            return
        self.next = now + self.every
        self.busy = threading.Thread(target=self._post, args=(body,), daemon=True)
        self.busy.start()

    def _post(self, body):
        req = urllib.request.Request(self.url, json.dumps(body).encode(), method="POST",
                                     headers={"x-alert-key": self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                status = f"da gui ({r.status})"
        except urllib.error.HTTPError as e:
            status = f"may chu tra loi {e.code}"
        except Exception:  # lỗi mạng không được làm dừng phần đo
            status = "loi mang"
        if status != self.status:
            print("Gửi app:", status, flush=True)
            self.status = status
