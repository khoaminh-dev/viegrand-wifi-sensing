"""Xem CSI trực tiếp và phát hiện chuyển động.

    python monitor.py                 # tự tìm cổng của bộ thu, mở cửa sổ đồ thị
    python monitor.py --headless      # chỉ in chữ
    python monitor.py --breath        # thêm ước lượng nhịp thở (THỬ NGHIỆM)

Trong cửa sổ đồ thị: phím c = hiệu chuẩn lại, q = thoát.
"""
import argparse
import queue
import sys
import threading
import time
from collections import Counter, deque

import numpy as np
import serial
from serial.tools import list_ports

import csi_core as core

BAUD = 921600


def open_port(name):
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = name, BAUD, 0.05
    s.dtr = False  # tránh kéo bo vào chế độ nạp
    s.rts = False
    s.open()
    return s


def find_receiver():
    ports = [p.device for p in list_ports.comports() if p.vid is not None]
    for name in ports:
        print(f"Thử {name} ...", flush=True)
        try:
            s = open_port(name)
        except serial.SerialException as e:
            print(f"  không mở được: {e}")
            continue
        parser, end = core.FrameParser(), time.time() + 7  # bo có thể vừa khởi động lại
        with s:
            while time.time() < end:
                if any(kind == "csi" for kind, _ in parser.feed(s.read(4096))):
                    return name
    return None


class Reader(threading.Thread):
    def __init__(self, port):
        super().__init__(daemon=True)
        self.serial = open_port(port)
        self.chunks = queue.Queue()
        self.stop = threading.Event()
        self.error = None

    def run(self):
        try:
            while not self.stop.is_set():
                d = self.serial.read(2048)
                if d:
                    self.chunks.put(d)
        except serial.SerialException as e:
            self.error = str(e)

    def close(self):
        self.stop.set()
        self.join(1)
        self.serial.close()


class App:
    CAL_PROMPT = "Hiệu chuẩn phòng trống: ra khỏi phòng trong {delay:.0f} s, sau đó đo {seconds:.0f} s."
    CAL_RETRY = "Nên hiệu chuẩn lại khi phòng trống."

    def __init__(self, args, reader):
        self.args, self.reader = args, reader
        self.parser = core.FrameParser()
        self.history = core.History()
        self.detector = core.Detector()
        self.frames = self.lost = 0
        self.last_seq = None
        self.rssi = 0
        self.rate = 0.0
        self.firmware_line = ""
        self.scores = deque(maxlen=240)  # 60 s
        self.moving_log = deque(maxlen=int(core.BREATH_WINDOW / core.Detector.STEP))
        self.labels = Counter()
        self.breath = ""
        self.record = [] if args.record else None
        self.t_step = self.t_second = self.t_breath = time.time()
        self.count_at_second = 0
        self.start_calibration(args.cal_delay)

    def start_calibration(self, delay):
        self.detector.reset()
        self.scores.clear()
        self.moving_log.clear()
        self.breath = ""
        self.cal_from = time.time() + delay
        self.cal_to = self.cal_from + self.args.cal_seconds
        print(self.CAL_PROMPT.format(delay=delay, seconds=self.args.cal_seconds), flush=True)

    def pump(self):
        while True:
            try:
                data = self.reader.chunks.get_nowait()
            except queue.Empty:
                break
            for kind, value in self.parser.feed(data):
                if kind == "text":
                    self.firmware_line = value
                    continue
                amp = core.amplitude(value)
                if amp is None:
                    continue
                if self.last_seq is not None and 1 < value["seq"] - self.last_seq < 100000:
                    self.lost += value["seq"] - self.last_seq - 1
                self.last_seq = value["seq"]
                self.frames += 1
                self.rssi = value["rssi"]
                self.history.add(value["seq"], amp)
                if self.record is not None:
                    self.record.append((value["seq"], value["rssi"], value["flags"], value["csi"]))
        now = time.time()
        if now - self.t_second >= 1:
            self.rate = (self.frames - self.count_at_second) / (now - self.t_second)
            self.count_at_second, self.t_second = self.frames, now
            self.send_led()
            if self.args.headless:
                self.print_status()
        if now - self.t_step >= core.Detector.STEP:
            self.t_step = now
            self.step(now)
        if self.args.breath and now - self.t_breath >= 2:
            self.t_breath = now
            self.update_breath()

    def step(self, now):
        d = self.detector
        if self.rate < 20 and self.frames:  # tín hiệu quá thưa, không kết luận
            d.moving = False
            return
        if now < self.cal_from:
            d.measure(self.history)
        elif not d.calibrated:
            if now < self.cal_to:
                d.collect(self.history)
            elif d.finish_calibration():
                print(f"Hiệu chuẩn xong: dao động nền {d.baseline:.4f}, ngưỡng bật {d.thr_on:.4f}, "
                      f"ngưỡng tắt {d.thr_off:.4f}, ngưỡng lệch phổ {d.profile_thr:.4f}", flush=True)
                if d.disturbed > 0.05:
                    print(f"CẢNH BÁO: {100 * d.disturbed:.0f}% thời gian hiệu chuẩn có dao động mạnh "
                          f"(có người cử động?). {self.CAL_RETRY}", flush=True)
            else:
                print("Hiệu chuẩn thất bại (không đủ dữ liệu), làm lại.", flush=True)
                self.start_calibration(3)
        else:
            d.update(self.history)
            self.moving_log.append(d.moving)
            self.labels[d.label()] += 1
        self.scores.append(d.score)

    def state(self):
        now = time.time()
        if self.rate < 20:
            return "KHÔNG CÓ TÍN HIỆU (kiểm tra bộ phát)"
        if now < self.cal_from:
            return f"Chuẩn bị hiệu chuẩn, rời phòng: còn {self.cal_from - now:.0f} s"
        if not self.detector.calibrated:
            return f"Đang hiệu chuẩn phòng trống: còn {max(0, self.cal_to - now):.0f} s"
        return {"CO CHUYEN DONG": "CÓ CHUYỂN ĐỘNG",
                "YEN, giong phong trong": "YÊN, giống lúc phòng trống"}.get(
            self.detector.label(), "YÊN, nhưng khác lúc phòng trống (người ngồi yên? đồ vật bị dời?)")

    def send_led(self):
        if self.rate < 20:
            return
        d = self.detector
        cmd = b"C" if not d.calibrated else (b"P" if d.moving else b"E")
        try:
            self.reader.serial.write(cmd)
        except serial.SerialException:
            pass

    def update_breath(self):
        label = "Nhịp thở (THỬ NGHIỆM, chưa kiểm chứng, không dùng cho y tế): "
        log = self.moving_log
        win = self.history.window(core.BREATH_WINDOW)
        if not self.detector.calibrated or len(log) < log.maxlen or win is None:
            self.breath = label + "đang gom 30 s dữ liệu"
        elif sum(log) > 0.05 * len(log):
            self.breath = label + "-- (có cử động)"
        else:
            bpm, conf = core.breathing_estimate(*win)
            value = f"{bpm:.0f} lần/phút" if bpm else "-- (không thấy nhịp rõ)"
            self.breath = label + f"{value}  [độ tin {conf:.2f}]"

    def numbers(self):
        total = self.frames + self.lost
        loss = 100 * self.lost / total if total else 0
        return (f"{self.rate:.0f} CSI/s  mất {loss:.2f}%  lỗi CRC {self.parser.crc_errors}  "
                f"RSSI {self.rssi} dBm")

    def print_status(self):
        d = self.detector
        thr = f"/{d.thr_on:.4f}" if d.calibrated else ""
        dist = f" lệch phổ {d.distance:.4f}" if np.isfinite(d.distance) else ""
        print(f"{self.numbers()}  dao động {d.score:.4f}{thr}{dist}  | {self.state()}", flush=True)
        if self.breath:
            print("   " + self.breath, flush=True)

    def finish(self):
        print(f"Tổng: {self.frames} gói CSI, {self.numbers()}")
        if self.labels:
            n = sum(self.labels.values())
            for k, v in self.labels.most_common():
                print(f"  {100 * v / n:5.1f}%  {k}")
        if self.record:
            np.savez_compressed(self.args.record,
                                seq=np.array([r[0] for r in self.record]),
                                rssi=np.array([r[1] for r in self.record]),
                                flags=np.array([r[2] for r in self.record]),
                                csi=np.stack([r[3] for r in self.record if len(r[3]) == len(self.record[-1][3])]))
            print("Đã lưu", self.args.record)


def run_headless(app, deadline):
    while time.time() < deadline and not app.reader.error:
        app.pump()
        time.sleep(0.02)


def run_gui(app, deadline, snapshot):
    import matplotlib
    if snapshot:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax_prof, ax_map, ax_score) = plt.subplots(3, 1, figsize=(11, 8.5), constrained_layout=True)
    title = fig.suptitle("")
    (line_now,) = ax_prof.plot([], [], label="hiện tại")
    (line_empty,) = ax_prof.plot([], [], "--", label="lúc phòng trống")
    ax_prof.set(title="Biên độ theo sóng mang con, chuẩn hóa (trái: L-LTF, phải: HT-LTF)",
                xlim=(0, 108), ylim=(0, 2))
    ax_prof.axvline(51.5, color="gray", linewidth=0.8)
    ax_prof.legend(loc="upper left")
    image = ax_map.imshow(np.ones((108, 2)), aspect="auto", origin="lower", extent=(-10, 0, 0, 108),
                          vmin=0.4, vmax=1.6, cmap="viridis")
    ax_map.set(title="10 giây gần nhất", xlabel="giây", ylabel="sóng mang con")
    (line_score,) = ax_score.plot([], [])
    line_thr = ax_score.axhline(0, color="red", linestyle=":", visible=False)
    ax_score.set(title="Độ dao động (đỏ: ngưỡng báo chuyển động)", xlabel="giây", xlim=(-60, 0))
    note = ax_score.text(0.01, 0.93, "", transform=ax_score.transAxes, va="top")

    closed = threading.Event()
    fig.canvas.mpl_connect("close_event", lambda e: closed.set())

    def on_key(event):
        if event.key == "c":
            app.start_calibration(app.args.cal_delay)
        elif event.key == "q":
            closed.set()

    fig.canvas.mpl_connect("key_press_event", on_key)
    if not snapshot:
        plt.show(block=False)

    def redraw():
        d = app.detector
        win = app.history.window(1.0)
        if win is not None:
            now = win[1].mean(axis=0)
            line_now.set_data(np.arange(len(now)), now)
            ax_prof.set_ylim(0, max(2.0, float(now.max()) * 1.15))
        if d.profile is not None:
            line_empty.set_data(np.arange(len(d.profile)), d.profile)
        else:
            line_empty.set_data([], [])
        n = min(len(app.history.a), 10 * core.TX_RATE_HZ)
        if n > 2:
            a = np.stack([app.history.a[i] for i in range(len(app.history.a) - n, len(app.history.a))])
            image.set_data(a.T)
            image.set_extent((app.history.t[-n] - app.history.t[-1], 0, 0, a.shape[1]))
            ax_map.set_xlim(-10, 0)
        s = np.array(app.scores, dtype=float)
        if len(s):
            line_score.set_data((np.arange(len(s)) - len(s) + 1) * core.Detector.STEP, s)
            top = np.nanmax(s) if np.isfinite(s).any() else 0.1
            ax_score.set_ylim(0, max(top, d.thr_on or 0) * 1.3 + 1e-3)
        line_thr.set_visible(d.calibrated)
        if d.calibrated:
            line_thr.set_ydata([d.thr_on, d.thr_on])
        note.set_text(app.breath)
        title.set_text(f"{app.state()}\n{app.numbers()}")
        title.set_color("crimson" if d.moving else "black")

    last = 0
    while time.time() < deadline and not closed.is_set() and not app.reader.error:
        app.pump()
        if not snapshot and time.time() - last > 0.2:
            last = time.time()
            redraw()
        if snapshot:
            time.sleep(0.02)
        else:
            plt.pause(0.02)
    if snapshot:
        redraw()
        fig.savefig(snapshot, dpi=100)
        print("Đã lưu ảnh", snapshot)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="cổng COM của bộ thu, vd COM10 (bỏ trống để tự tìm)")
    ap.add_argument("--cal-delay", type=float, default=15, help="giây chờ để rời phòng (mặc định 15)")
    ap.add_argument("--cal-seconds", type=float, default=30, help="giây đo phòng trống (mặc định 30)")
    ap.add_argument("--headless", action="store_true", help="không mở đồ thị, chỉ in chữ")
    ap.add_argument("--breath", action="store_true", help="ước lượng nhịp thở (THỬ NGHIỆM)")
    ap.add_argument("--seconds", type=float, help="tự dừng sau số giây này")
    ap.add_argument("--record", help="lưu CSI thô ra file .npz")
    ap.add_argument("--snapshot", help="chạy không cửa sổ, lưu đồ thị cuối ra PNG (cần --seconds)")
    args = ap.parse_args()
    if args.snapshot and not args.seconds:
        ap.error("--snapshot cần --seconds")
    if args.cal_seconds < 10:
        ap.error("--cal-seconds tối thiểu 10")

    port = args.port or find_receiver()
    if not port:
        sys.exit("Không tìm thấy bộ thu. Cắm cổng USB-UART của bo S3 rồi thử lại, hoặc chỉ định --port.")
    try:
        reader = Reader(port)
    except serial.SerialException as e:
        sys.exit(f"Không mở được {port}: {e}\nĐóng Serial Monitor hoặc chương trình khác đang giữ cổng.")
    print("Đang đọc", port)
    reader.start()
    app = App(args, reader)
    deadline = time.time() + args.seconds if args.seconds else float("inf")
    try:
        if args.headless:
            run_headless(app, deadline)
        else:
            run_gui(app, deadline, args.snapshot)
    except KeyboardInterrupt:
        pass
    finally:
        if reader.error:
            print("Lỗi serial:", reader.error)
        app.finish()
        reader.close()


if __name__ == "__main__":
    main()
