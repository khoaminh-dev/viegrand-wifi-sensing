"""Kiểm app_sender bằng máy chủ giả trên máy này.  python test_sender.py"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import app_sender

got = []


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        got.append((self.headers["x-alert-key"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


sys.stdout.reconfigure(encoding="utf-8", errors="replace")
srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
state = dict(heart=74.26, heart_ok=False, breath=None, breath_ok=False, demo=True)
s = app_sender.Sender("khoa-thu", f"http://127.0.0.1:{srv.server_port}/", every=10)
for _ in range(5):
    s.offer(app_sender.payload("wifi-csi-1", state, False))
s.busy.join(5)
assert len(got) == 1 and got[0][0] == "khoa-thu", got
b = got[0][1]
assert b["heart_bpm"] == 74.3 and b["breath_bpm"] is None and b["simulated"] and b["heart_quality"] == "weak"
srv.shutdown()
srv.server_close()
bad = app_sender.Sender("k", "http://127.0.0.1:9/", every=0)
t = time.time()
bad.offer(b)
assert time.time() - t < 0.5
bad.busy.join(10)
assert bad.status == "loi mang", bad.status
print("OK  gửi đúng định dạng, giãn nhịp, lỗi mạng không chặn")
