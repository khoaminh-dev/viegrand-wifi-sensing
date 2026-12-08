"""Bảng chỉ số chỉ dùng 2 ESP: chuyển động, mức cử động, nhịp thở, nhịp tim (THỬ NGHIỆM).

    python dashboard.py                  # tự tìm cổng bộ thu
    python dashboard.py --headless       # chỉ in chữ

KHÔNG dùng cho y tế hay cấp cứu. Nhịp tim là con số thử nghiệm, chưa tin được.
"""
import argparse
import csv
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import numpy as np
import serial

import csi_core as core
import monitor

STEP = core.Detector.STEP
SESSION_SECONDS = 60
PACE_PER_MIN = 12
REF_FIELDS = ["luc", "loai", "tham_chieu", "csi", "so_lan_uoc_luong", "do_tin", "lech", "seq_cuoi"]


def duration(seconds):
    m, s = divmod(int(seconds), 60)
    return f"{m} ph {s:02d} s" if m else f"{s} s"


class DashApp(monitor.App):
    WEAK_BREATH = False  # True: vẫn hiện số nhịp thở khi tín hiệu yếu (có ghi rõ)

    def __init__(self, args, reader):
        self.log_dir = Path(args.log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.ref_path = self.log_dir / "so_sanh.csv"
        self.refs = []
        if self.ref_path.exists():
            with open(self.ref_path, newline="", encoding="utf-8") as f:
                self.refs = list(csv.DictReader(f))
        self.metrics_file = open(self.log_dir / f"chi_so_{datetime.now():%Y%m%d_%H%M%S}.csv",
                                 "w", newline="", encoding="utf-8")
        self.metrics = csv.writer(self.metrics_file)
        self.metrics.writerow(["luc", "trang_thai", "muc_cu_dong", "co_cu_dong", "yen_lien_tuc_s", "so_dot_cu_dong",
                               "nhip_tho", "tin_tho", "nhip_tim_thu_nghiem", "tin_tim", "csi_moi_giay", "rssi"])
        self.session = None
        self.message = ""
        self.t_log = 0
        super().__init__(args, reader)

    # ----- chỉ số cử động -----
    def reset_metrics(self):
        self.total_quiet = self.total_moving = self.quiet_streak = 0.0
        self.episodes = 0
        self.was_moving = False
        self.level = float("nan")
        self.level_hist = deque(maxlen=int(300 / STEP))
        self.moving_hist = deque(maxlen=int(300 / STEP))
        self.vitals_hist = deque(maxlen=150)
        self.breath_bpm = self.heart_bpm = None
        self.breath_conf = self.heart_conf = 0.0
        self.breath_strong = False
        self.heart_raw = deque(maxlen=8)
        self.heart_spec = None
        self.projection = None
        self.breath_note = self.heart_note = "chờ hiệu chuẩn xong"
        self.last_step = time.time()

    def start_calibration(self, delay):
        self.reset_metrics()
        self.session = None
        super().start_calibration(delay)

    def step(self, now):
        elapsed = min(now - self.last_step, 1.0)
        self.last_step = now
        super().step(now)
        d = self.detector
        if d.calibrated and self.rate >= 20:
            self.level = core.motion_level(d.score, d.baseline, d.thr_on)
            if d.moving:
                self.total_moving += elapsed
                self.quiet_streak = 0.0
                self.episodes += not self.was_moving
            else:
                self.total_quiet += elapsed
                self.quiet_streak += elapsed
            self.was_moving = d.moving
            self.level_hist.append(self.level)
            self.moving_hist.append(d.moving)
        else:
            self.level = float("nan")
            self.quiet_streak = 0.0
        self.tick_session(now)
        if now - self.t_log >= 1:
            self.t_log = now
            self.write_metrics()

    def restlessness(self):
        """Phần trăm thời gian có cử động trong 5 phút gần nhất."""
        return 100 * sum(self.moving_hist) / len(self.moving_hist) if self.moving_hist else float("nan")

    def quiet_for(self, seconds):
        n = int(seconds / STEP)
        if len(self.moving_log) < n:
            return False, "đang gom dữ liệu"
        recent = list(self.moving_log)[-n:]
        if sum(recent) > 0.05 * n:
            return False, "có cử động, cần ngồi yên"
        return True, ""

    def wave(self):
        """Đoạn sóng CSI 10 s gần nhất trong dải nhịp tim, hoặc None."""
        win = self.history.window(core.HEART_WINDOW)
        if win is None or self.rate < 20:
            return None
        if self.projection is None or len(self.projection["weights"]) != win[1].shape[1]:
            self.projection = core.wave_projection(*win, "tim")
        return core.wave(*win, self.projection, seconds=10.0, trim=0.4)

    def wave_caption(self):
        if self.rate < 20:
            return "mất tín hiệu", "gray"
        if not self.detector.calibrated:
            return "đang hiệu chuẩn", "gray"
        if self.detector.moving or not self.quiet_for(10)[0]:
            return "CÓ CỬ ĐỘNG: sóng này là do cử động", "orange"
        if self.heart_conf >= core.HEART_CLEAR:
            return "có một nhịp nổi trội (chưa chắc là tim)", "lime"
        return "không có nhịp nổi trội: phần lớn là nhiễu", "gray"

    # ----- nhịp thở, nhịp tim (monitor.App gọi mỗi 2 s) -----
    def update_breath(self):
        win = self.history.window(core.HEART_WINDOW)
        if win is not None:  # cập nhật cách trộn sóng mang con cho khung sóng
            self.projection = core.wave_projection(*win, "tim", previous=self.projection)
        if not self.detector.calibrated or self.rate < 20:
            self.breath_bpm = self.heart_bpm = None
            self.heart_raw.clear()
            self.breath_note = self.heart_note = "chờ hiệu chuẩn / tín hiệu"
            return
        ok, why = self.quiet_for(core.BREATH_WINDOW)
        win = self.history.window(core.BREATH_WINDOW) if ok else None
        self.breath_bpm, self.breath_conf, self.breath_strong = None, 0.0, False
        if win is not None:
            self.breath_bpm, self.breath_conf = core.breathing_estimate(*win)
            self.breath_strong = self.breath_bpm is not None
            if not self.breath_strong and self.WEAK_BREATH:
                self.breath_bpm, self.breath_conf = core.breathing_estimate(*win, weak=True)
                self.breath_note = f"tín hiệu YẾU (độ tin {self.breath_conf:.2f}): số này dễ sai"
            else:
                self.breath_note = f"độ tin {self.breath_conf:.2f}" if self.breath_bpm else "không thấy nhịp rõ"
        else:
            self.breath_note = why or "đang gom dữ liệu"

        ok, why = self.quiet_for(core.HEART_WINDOW)
        win = self.history.window(core.HEART_WINDOW) if ok else None
        result = None
        if win is not None:
            result = core.heart_estimate(*win, breath_hz=self.breath_bpm / 60 if self.breath_strong else None)
        if result:
            self.heart_raw.append((result["bpm"], result["confidence"]))
            self.heart_bpm = float(np.median([r[0] for r in self.heart_raw]))
            self.heart_conf = float(np.median([r[1] for r in self.heart_raw]))
            self.heart_spec = (result["freqs"] * 60, result["spectrum"])
            self.heart_note = ("có đỉnh rõ, vẫn chưa chắc là tim" if self.heart_conf >= core.HEART_CLEAR
                               else "tín hiệu YẾU: số này gần như đoán mò")
        else:
            self.heart_raw.clear()
            self.heart_bpm, self.heart_spec = None, None
            self.heart_note = why or "đang gom dữ liệu"
        self.vitals_hist.append((time.time(), self.breath_bpm, self.heart_bpm))
        self.collect_session(result)

    # ----- tự kiểm: đếm mạch bằng tay, thở theo nhịp mẫu -----
    def start_session(self, kind):
        if not self.detector.calibrated:
            self.message = "Đợi hiệu chuẩn xong đã."
            return
        self.session = dict(kind=kind, t0=time.time(), values=[], conf=[], done=False)
        self.message = ""

    def collect_session(self, heart):
        s = self.session
        if not s or s["done"]:
            return
        age = time.time() - s["t0"]
        # chỉ lấy ước lượng có cửa sổ nằm trọn trong lượt đo
        if s["kind"] == "mach" and age >= core.HEART_WINDOW and heart:
            s["values"].append(heart["bpm"])
            s["conf"].append(heart["confidence"])
        elif s["kind"] == "tho" and age >= core.BREATH_WINDOW and self.breath_bpm:
            s["values"].append(self.breath_bpm)
            s["conf"].append(self.breath_conf)

    def tick_session(self, now):
        s = self.session
        if s and not s["done"] and now - s["t0"] >= SESSION_SECONDS:
            s["done"] = True
            if s["kind"] == "tho":
                self.save_reference("tho", PACE_PER_MIN, s)
                self.session = None
            else:
                self.message = "Hết 60 s. Gõ số nhịp đếm được vào ô bên dưới rồi bấm Enter."

    def submit_count(self, text):
        s = self.session
        if not s or s["kind"] != "mach" or not s["done"]:
            if text.strip():
                self.message = "Bấm 'Đếm mạch 60 s' và đợi hết giờ rồi mới nhập."
            return False
        try:
            count = int(text.strip())
        except ValueError:
            count = 0
        if not 30 <= count <= 200:
            self.message = "Nhập số nhịp trong 60 s (30 đến 200)."
            return False
        self.save_reference("tim", count, s)
        self.session = None
        return True

    def save_reference(self, kind, reference, s):
        csi = float(np.median(s["values"])) if s["values"] else None
        row = dict(luc=f"{datetime.now():%Y-%m-%d %H:%M:%S}", loai=kind, tham_chieu=reference,
                   csi="" if csi is None else f"{csi:.1f}", so_lan_uoc_luong=len(s["values"]),
                   do_tin=f"{np.median(s['conf']):.2f}" if s["conf"] else "",
                   lech="" if csi is None else f"{csi - reference:+.1f}",
                   seq_cuoi=self.last_seq)  # để khớp lại với CSI thô lưu bằng --record
        new = not self.ref_path.exists()
        with open(self.ref_path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, REF_FIELDS)
            if new:
                w.writeheader()
            w.writerow(row)
        self.refs.append(row)
        name = "Nhịp tim" if kind == "tim" else "Nhịp thở"
        self.message = (f"{name}: tham chiếu {reference}, CSI không ra số (có cử động hoặc tín hiệu kém)."
                        if csi is None else
                        f"{name}: tham chiếu {reference}, CSI {csi:.0f}, lệch {csi - reference:+.0f}.")
        print(self.message, flush=True)

    def reference_summary(self):
        lines = []
        for kind, name in (("tim", "Tim"), ("tho", "Thở")):
            pairs = [(float(r["tham_chieu"]), float(r["csi"])) for r in self.refs if r["loai"] == kind and r["csi"]]
            if not pairs:
                lines.append(f"{name}: chưa so lần nào")
                continue
            ref, est = np.array(pairs).T
            line = f"{name}: {len(pairs)} lần, lệch TB {np.abs(est - ref).mean():.1f}/phút"
            if kind == "tim" and len(pairs) >= 3:  # mốc để biết CSI có hơn đoán mò không
                line += f" (cứ đoán trung bình: {np.abs(ref - ref.mean()).mean():.1f})"
            lines.append(line)
        return "\n".join(lines)

    def session_text(self):
        s = self.session
        if not s or s["done"]:
            return self.message
        age = time.time() - s["t0"]
        left = max(0, SESSION_SECONDS - age)
        if s["kind"] == "mach":
            return f"ĐẾM MẠCH Ở CỔ TAY, ngồi yên. Còn {left:.0f} s"
        phase = (age * PACE_PER_MIN / 60) % 1
        return f"{'HÍT VÀO' if phase < 0.5 else 'THỞ RA'} theo vòng tròn. Còn {left:.0f} s"

    # ----- ghi, in -----
    def write_metrics(self):
        d = self.detector
        num = lambda v, f=".1f": "" if v is None or not np.isfinite(v) else format(v, f)
        self.metrics.writerow([f"{datetime.now():%H:%M:%S}", self.state(), num(self.level, ".0f"), int(d.moving),
                               f"{self.quiet_streak:.0f}", self.episodes, num(self.breath_bpm), num(self.breath_conf, ".2f"),
                               num(self.heart_bpm), num(self.heart_conf, ".2f"), f"{self.rate:.0f}", self.rssi])
        self.metrics_file.flush()

    def vital_text(self, value):
        return "--" if value is None else f"{value:.0f}"

    def print_status(self):
        level = "--" if not np.isfinite(self.level) else f"{self.level:.0f}"
        print(f"{self.rate:.0f} CSI/s | {self.state()} | cử động {level}/100, {self.episodes} đợt | "
              f"thở {self.vital_text(self.breath_bpm)} ({self.breath_note}) | "
              f"tim THỬ NGHIỆM {self.vital_text(self.heart_bpm)} ({self.heart_note})", flush=True)
        if self.session_text():
            print("   " + self.session_text(), flush=True)

    def finish(self):
        super().finish()
        print(f"Yên {duration(self.total_quiet)}, cử động {duration(self.total_moving)}, {self.episodes} đợt.")
        print(self.reference_summary())
        self.metrics_file.close()
        print("Nhật ký trong", self.log_dir)


def run_gui(app, deadline, snapshot):
    import matplotlib
    if snapshot:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.widgets import Button, TextBox

    fig = plt.figure(figsize=(13.5, 8.5))
    left = fig.add_axes([0.02, 0.11, 0.44, 0.86])
    left.axis("off")

    def label(y, size=12, **kw):
        return left.text(0.0, y, "", transform=left.transAxes, fontsize=size, va="top", **kw)

    state = label(1.00, 15, fontweight="bold", wrap=True)
    motion = label(0.935, 12, linespacing=1.5)
    left.text(0.0, 0.655, "NHỊP THỞ (thử nghiệm)", transform=left.transAxes, fontsize=11)
    breath = label(0.63, 34, fontweight="bold")
    breath_note = label(0.545, 10)
    left.text(0.0, 0.49, "NHỊP TIM: THỬ NGHIỆM, CHƯA TIN ĐƯỢC", transform=left.transAxes, fontsize=11, color="crimson")
    heart = label(0.46, 34, fontweight="bold")
    heart_note = label(0.375, 10)
    refs = label(0.30, 10, linespacing=1.5)
    session = label(0.18, 12, color="navy", wrap=True)
    pacer = left.scatter([0.8], [0.58], s=[0], transform=left.transAxes, color="tab:blue", alpha=0.5, clip_on=False)
    fig.text(0.02, 0.085, "Không dùng cho y tế hay cấp cứu. Thấy không khỏe thì đo bằng thiết bị y tế và gọi người giúp.",
             fontsize=9, color="gray")

    ax_wave = fig.add_axes([0.53, 0.635, 0.45, 0.32])
    ax_wave.set_facecolor("black")
    ax_wave.set_title("Sóng CSI thật, lọc 0,8-2 Hz (10 s). KHÔNG PHẢI ĐIỆN TÂM ĐỒ", color="crimson", fontsize=11)
    ax_wave.set(xlim=(-10, 0), ylim=(-3.5, 3.5))
    ax_wave.set_xticks(np.arange(-10, 0.1, 1))
    ax_wave.set_xticks(np.arange(-10, 0.1, 0.2), minor=True)
    ax_wave.set_yticks(np.arange(-3, 4, 1))
    ax_wave.tick_params(labelleft=False)
    ax_wave.grid(which="major", color="#14532d", linewidth=1.0)
    ax_wave.grid(which="minor", axis="x", color="#0b2e1a", linewidth=0.5)
    (line_wave,) = ax_wave.plot([], [], color="lime", linewidth=2)
    wave_note = ax_wave.text(0.01, 0.96, "", transform=ax_wave.transAxes, va="top", fontsize=10, color="gray")
    ax_level = fig.add_axes([0.53, 0.455, 0.45, 0.12])
    (line_level,) = ax_level.plot([], [])
    ax_level.axhline(50, color="red", linestyle=":")
    ax_level.set_title("Mức cử động 0-100 (5 phút)", fontsize=10)
    ax_level.set(xlim=(-300, 0), ylim=(0, 105))
    ax_vital = fig.add_axes([0.53, 0.285, 0.45, 0.12])
    (line_breath,) = ax_vital.plot([], [], ".-", label="thở")
    (line_heart,) = ax_vital.plot([], [], ".-", color="crimson", label="tim (thử nghiệm)")
    ax_vital.set_title("Lần/phút (5 phút)", fontsize=10)
    ax_vital.set(xlim=(-300, 0), ylim=(0, 125))
    ax_vital.legend(loc="upper left", fontsize=8)
    ax_spec = fig.add_axes([0.53, 0.12, 0.45, 0.11])
    (line_spec,) = ax_spec.plot([], [], color="crimson")
    ax_spec.set_title("Phổ dải nhịp tim: nhiều đỉnh ngang nhau = đừng tin con số", fontsize=10)
    ax_spec.set(xlim=(48, 120), ylim=(0, 1.05))

    b_cal = Button(fig.add_axes([0.02, 0.015, 0.13, 0.05]), "Hiệu chuẩn lại")
    b_pulse = Button(fig.add_axes([0.16, 0.015, 0.14, 0.05]), "Đếm mạch 60 s")
    b_breath = Button(fig.add_axes([0.31, 0.015, 0.19, 0.05]), f"Thở theo nhịp {PACE_PER_MIN}/phút")
    box = TextBox(fig.add_axes([0.70, 0.015, 0.08, 0.05]), "Số mạch đếm trong 60 s: ")
    b_cal.on_clicked(lambda e: app.start_calibration(app.args.cal_delay))
    b_pulse.on_clicked(lambda e: app.start_session("mach"))
    b_breath.on_clicked(lambda e: app.start_session("tho"))

    def submit(text):
        if app.submit_count(text):
            box.set_val("")

    box.on_submit(submit)
    closed = threading.Event()
    fig.canvas.mpl_connect("close_event", lambda e: closed.set())
    if not snapshot:
        plt.show(block=False)

    def redraw():
        now = time.time()
        d = app.detector
        state.set_text(app.state())
        state.set_color("crimson" if d.moving else "black")
        level = "--" if not np.isfinite(app.level) else f"{app.level:.0f}/100"
        restless = app.restlessness()
        motion.set_text(f"Mức cử động: {level}\n"
                        f"Đang yên liên tục: {duration(app.quiet_streak)}\n"
                        f"Tổng yên {duration(app.total_quiet)}, cử động {duration(app.total_moving)}\n"
                        f"Số đợt cử động: {app.episodes}\n"
                        f"Trằn trọc (5 phút): {'--' if not np.isfinite(restless) else f'{restless:.0f}%'}\n"
                        f"Tín hiệu: {app.numbers()}")
        breath.set_text(app.vital_text(app.breath_bpm) + " lần/phút")
        breath_note.set_text(app.breath_note)
        heart.set_text(app.vital_text(app.heart_bpm) + " nhịp/phút")
        heart.set_color("black" if app.heart_conf >= core.HEART_CLEAR else "darkgray")
        note = app.heart_note
        if app.heart_bpm and np.isfinite(d.distance) and d.distance <= d.profile_thr:
            note += "\nPhổ giống phòng trống: nếu không có ai ngồi thì đây là nhiễu."
        heart_note.set_text(note)
        refs.set_text("So với đếm tay / nhịp mẫu:\n" + app.reference_summary())
        session.set_text(app.session_text())
        s = app.session
        if s and s["kind"] == "tho" and not s["done"]:
            phase = (now - s["t0"]) * PACE_PER_MIN / 60
            pacer.set_sizes([300 + 4000 * (0.5 - 0.5 * np.cos(2 * np.pi * phase))])
        else:
            pacer.set_sizes([0])
        v = np.array(app.level_hist, dtype=float)
        line_level.set_data((np.arange(len(v)) - len(v) + 1) * STEP, v)
        if app.vitals_hist:
            t = np.array([x[0] - now for x in app.vitals_hist])
            line_breath.set_data(t, np.array([np.nan if x[1] is None else x[1] for x in app.vitals_hist], float))
            line_heart.set_data(t, np.array([np.nan if x[2] is None else x[2] for x in app.vitals_hist], float))
        else:
            line_breath.set_data([], [])
            line_heart.set_data([], [])
        line_spec.set_data(*(app.heart_spec if app.heart_spec else ([], [])))
        wave = app.wave()
        line_wave.set_data(*(wave if wave else ([], [])))
        text, color = app.wave_caption()
        wave_note.set_text(text if wave else "đang gom 20 s dữ liệu")
        wave_note.set_color(color)
        line_wave.set_color("lime" if color == "lime" else "orange" if color == "orange" else "#7fbf7f")

    last = 0
    while time.time() < deadline and not closed.is_set() and not app.reader.error:
        app.pump()
        if snapshot:
            time.sleep(0.02)
            continue
        pacing = app.session is not None and app.session["kind"] == "tho"
        if time.time() - last > (0.1 if pacing else 0.2):
            last = time.time()
            redraw()
        plt.pause(0.02)
    if snapshot:
        redraw()
        fig.savefig(snapshot, dpi=100)
        print("Đã lưu ảnh", snapshot)


def main(app_class=DashApp, gui=run_gui, cal_delay=15, cal_seconds=30, doc=__doc__):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="cổng COM của bộ thu (bỏ trống để tự tìm)")
    ap.add_argument("--cal-delay", type=float, default=cal_delay, help="giây chờ trước khi hiệu chuẩn")
    ap.add_argument("--cal-seconds", type=float, default=cal_seconds, help="giây hiệu chuẩn")
    ap.add_argument("--headless", action="store_true", help="chỉ in chữ")
    ap.add_argument("--seconds", type=float, help="tự dừng sau số giây này")
    ap.add_argument("--record", help="lưu CSI thô ra file .npz")
    ap.add_argument("--snapshot", help="không mở cửa sổ, lưu ảnh cuối ra PNG (cần --seconds)")
    ap.add_argument("--log-dir", default=str(Path(__file__).resolve().parent / "logs"))
    args = ap.parse_args()
    args.breath = True  # để monitor.App gọi update_breath
    if args.snapshot and not args.seconds:
        ap.error("--snapshot cần --seconds")
    if args.cal_seconds < 10:
        ap.error("--cal-seconds tối thiểu 10")
    port = args.port or monitor.find_receiver()
    if not port:
        sys.exit("Không tìm thấy bộ thu. Cắm cổng USB-UART của bo S3 rồi thử lại, hoặc chỉ định --port.")
    try:
        reader = monitor.Reader(port)
    except serial.SerialException as e:
        sys.exit(f"Không mở được {port}: {e}\nĐóng chương trình khác đang giữ cổng (monitor.py, Serial Monitor).")
    print("Đang đọc", port)
    reader.start()
    app = app_class(args, reader)
    deadline = time.time() + args.seconds if args.seconds else float("inf")
    try:
        if args.headless:
            monitor.run_headless(app, deadline)
        else:
            gui(app, deadline, args.snapshot)
    except KeyboardInterrupt:
        pass
    finally:
        if reader.error:
            print("Lỗi serial:", reader.error)
        app.finish()
        reader.close()


if __name__ == "__main__":
    main()
