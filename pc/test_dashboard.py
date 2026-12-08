"""Chạy toàn bộ bảng chỉ số bằng dữ liệu TỔNG HỢP và đồng hồ giả.  python test_dashboard.py"""
import argparse
import csv
import queue
import sys
import tempfile
from pathlib import Path

import numpy as np

import csi_core as core
import dashboard
import monitor
from test_core import make_frame

rng = np.random.default_rng(5)
BASE = 1 + 0.2 * np.sin(np.linspace(0, 9, 128))


class Clock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s


class FakeSerial:
    def write(self, data):
        pass


class FakeReader:
    def __init__(self):
        self.chunks, self.serial, self.error = queue.Queue(), FakeSerial(), None


def frame(seq, vitals, moving):
    t = seq / 100
    a = BASE + rng.normal(0, 0.03, 128)
    if vitals:  # thở 12 lần/phút, "tim" 72 nhịp/phút, đều là sóng sin giả
        a += np.where(np.arange(128) % 7 == 0, 0.05, 0.006) * np.sin(2 * np.pi * 0.2 * t)
        a += np.where(np.arange(128) % 5 == 0, 0.02, 0.004) * np.sin(2 * np.pi * 1.2 * t)
    if moving:
        a += 0.2 * np.sin(2 * np.pi * 1.3 * t + np.linspace(0, 12, 128))
    csi = np.zeros(256, np.int8)
    csi[1::2] = np.clip(np.round(40 * a), -127, 127)
    return make_frame(seq, csi)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    clock = Clock()
    monitor.time = dashboard.time = clock
    reader, seq = FakeReader(), 0
    with tempfile.TemporaryDirectory() as tmp:
        args = argparse.Namespace(cal_delay=0, cal_seconds=30, record=None, headless=False, breath=True, log_dir=tmp)
        app = dashboard.DashApp(args, reader)

        def run(seconds, vitals=True, moving=False):
            nonlocal seq
            for _ in range(int(seconds * 4)):
                reader.chunks.put(b"".join(frame(seq + i, vitals, moving) for i in range(25)))
                seq += 25
                clock.now += 0.25
                app.pump()

        run(5, vitals=False)
        app.start_calibration(0)
        run(32, vitals=False)
        assert app.detector.calibrated
        run(45)
        assert app.episodes == 0 and app.total_quiet > 30
        assert abs(app.breath_bpm - 12) < 1, app.breath_bpm
        assert abs(app.heart_bpm - 72) < 3 and app.heart_conf >= core.HEART_CLEAR, (app.heart_bpm, app.heart_conf)
        print(f"OK  yên: thở {app.breath_bpm:.1f}, tim {app.heart_bpm:.1f} (sóng giả 12 và 72)")

        app.start_session("mach")
        assert not app.submit_count("70")  # chưa hết giờ
        run(62)
        assert app.session["done"] and not app.submit_count("abc")
        assert app.submit_count("70")
        app.start_session("tho")
        run(62)
        assert app.session is None
        with open(Path(tmp) / "so_sanh.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert [r["loai"] for r in rows] == ["tim", "tho"] and abs(float(rows[0]["lech"]) - 2) < 3, rows
        assert abs(float(rows[1]["lech"])) < 1, rows
        print("OK  đếm mạch và thở theo nhịp: ghi đúng vào so_sanh.csv")

        run(10, moving=True)
        assert app.episodes == 1 and app.level > 50 and app.heart_bpm is None and app.breath_bpm is None
        print(f"OK  cử động: mức {app.level:.0f}/100, 1 đợt, ngừng đưa nhịp thở và nhịp tim")
        run(40)
        assert app.episodes == 1 and app.heart_bpm and app.restlessness() > 0
        app.finish()


if __name__ == "__main__":
    main()
