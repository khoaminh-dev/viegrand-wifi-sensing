"""Đếm người THÔ bằng 2 ESP: học mẫu 0, 1, 2, 3 người rồi ước lượng số người đang cử động.

    python people.py                         # mở cửa sổ, bấm nút "Học N người"
    python people.py --learn 0,1,2,3         # tự chạy lần lượt các lượt học, rồi đếm
    python people.py --headless --seconds 120

Mỗi lượt học: có `--learn-delay` giây để vào vị trí, rồi `--learn-seconds` giây cử động tự nhiên (đi lại, ngồi
xuống đứng lên). Học đúng căn phòng và đúng vị trí hai bo sẽ dùng sau; đổi chỗ hai bo thì học lại.
Chỉ là ước lượng thô, không dùng cho an toàn hay y tế.
"""
import argparse
import csv
import sys
import threading
import time
from collections import Counter, deque
from datetime import datetime
from pathlib import Path

import numpy as np
import serial

import counting
import csi_core as core
import monitor

STEP = core.Detector.STEP
LEVELS = (0, 1, 2, 3)
COLORS = {0: "tab:gray", 1: "tab:blue", 2: "tab:orange", 3: "tab:green"}


class PeopleApp(monitor.App):
    def __init__(self, args, reader):
        self.log_dir = Path(args.log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.model_path = Path(args.model)
        self.model = counting.CountModel()
        self.loaded = self.model.load(self.model_path)
        self.learn = None
        self.todo = list(getattr(args, "learn_list", []))
        self.recent = deque(maxlen=int(5 / STEP))
        self.estimate, self.margin = None, 0.0
        self.feat = None
        self.holdout = self.model.holdout()
        self.message = "Mẫu đã học lần trước được dùng lại." if self.loaded else ""
        self.est_hist = deque(maxlen=int(300 / STEP))
        self.motion_hist = deque(maxlen=int(300 / STEP))
        self.t_log = 0
        self.log_file = open(self.log_dir / f"dem_nguoi_{datetime.now():%Y%m%d_%H%M%S}.csv", "w",
                             newline="", encoding="utf-8")
        self.log = csv.writer(self.log_file)
        self.log.writerow(["luc", "trang_thai", "uoc_luong", "do_ro", "log_dao_dong", "csi_moi_giay", "rssi"])
        super().__init__(args, reader)
        if self.todo:
            self.start_learning(self.todo.pop(0))

    def start_calibration(self, delay):
        pass  # không có bước phòng trống riêng: lượt học "0 người" đã là nền

    # ----- học mẫu -----
    def start_learning(self, k):
        now = time.time()
        ready = now + self.args.learn_delay
        self.learn = dict(k=k, ready=ready, end=ready + self.args.learn_seconds, rows=[])
        self.recent.clear()
        self.estimate = None
        self.message = ""
        print(f"Học {k} người: {self.args.learn_delay:.0f} s vào vị trí, rồi {self.args.learn_seconds:.0f} s "
              f"{'không ai ở trong phòng' if k == 0 else 'cử động tự nhiên'}.", flush=True)

    def finish_learning(self):
        L, self.learn = self.learn, None
        rows = L["rows"]
        if len(rows) < counting.MIN_ROWS:
            self.message = f"Học {L['k']} người: không đủ dữ liệu ({len(rows)} dòng), thử lại."
        else:
            self.model.set_rows(L["k"], rows)
            self.model.save(self.model_path)
            self.holdout = self.model.holdout()
            self.message = f"Đã học {L['k']} người ({len(rows)} dòng)."
            if self.holdout is not None:
                self.message += f" Tự kiểm trên mẫu học: đúng {100 * self.holdout:.0f}%."
        print(self.message, flush=True)
        if self.todo:
            self.start_learning(self.todo.pop(0))

    def clear_model(self):
        self.model.clear()
        self.holdout = None
        self.estimate = None
        self.recent.clear()
        try:
            self.model_path.unlink()
        except OSError:
            pass
        self.message = "Đã xóa mẫu."

    # ----- mỗi 0,25 s -----
    def step(self, now):
        if self.rate < 20 and self.frames:
            self.estimate, self.feat = None, None
            self.recent.clear()
            return
        win = self.history.window(counting.WINDOW)
        f = counting.features(win[1]) if win is not None else None
        self.feat = f
        L = self.learn
        if L:
            if now >= L["end"]:
                self.finish_learning()
            elif f is not None and now >= L["ready"] + counting.WINDOW:
                L["rows"].append(f)  # cửa sổ nằm trọn trong lượt học
        elif f is not None and self.model.ready:
            k, self.margin = self.model.predict(f)
            self.recent.append(k)
            self.estimate = Counter(self.recent).most_common(1)[0][0]
        else:
            self.estimate = None
        self.est_hist.append(np.nan if self.estimate is None else self.estimate)
        self.motion_hist.append(np.nan if f is None else f[0])
        if now - self.t_log >= 1:
            self.t_log = now
            self.write_log()

    def state(self):
        now = time.time()
        if self.rate < 20:
            return "KHÔNG CÓ TÍN HIỆU (kiểm tra bộ phát)"
        L = self.learn
        if L:
            if now < L["ready"]:
                where = "ra khỏi phòng" if L["k"] == 0 else "vào vị trí"
                return f"Chuẩn bị học {L['k']} người: {where}, còn {L['ready'] - now:.0f} s"
            return f"ĐANG HỌC {L['k']} người: cử động tự nhiên, còn {max(0, L['end'] - now):.0f} s"
        if not self.model.ready:
            return "Chưa có mẫu: học ít nhất 2 mức (ví dụ 0 và 1 người)"
        if self.estimate is None:
            return "Đang gom 5 s dữ liệu"
        return "Ước lượng số người"

    def trained_text(self):
        return "   ".join(f"{k}: {'%d dòng' % len(self.model.rows[k]) if k in self.model.rows else '--'}"
                          for k in LEVELS)

    def send_led(self):
        if self.rate < 20:
            return
        cmd = b"C" if self.estimate is None else (b"P" if self.estimate > 0 else b"E")
        try:
            self.reader.serial.write(cmd)
        except serial.SerialException:
            pass

    def write_log(self):
        f = self.feat
        self.log.writerow([f"{datetime.now():%H:%M:%S}", self.state(), "" if self.estimate is None else self.estimate,
                           f"{self.margin:.2f}" if self.estimate is not None else "",
                           "" if f is None else f"{f[0]:.3f}", f"{self.rate:.0f}", self.rssi])
        self.log_file.flush()

    def print_status(self):
        est = "--" if self.estimate is None else f"{self.estimate} người"
        f = "--" if self.feat is None else f"{self.feat[0]:.2f}"
        print(f"{self.rate:.0f} CSI/s | {self.state()} | {est} (độ rõ {self.margin:.2f}) | log dao động {f}",
              flush=True)

    def finish(self):
        super().finish()
        self.log_file.close()
        print("Mẫu:", self.trained_text(), "| nhật ký trong", self.log_dir)


def run_gui(app, deadline, snapshot):
    import matplotlib
    if snapshot:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.widgets import Button

    fig = plt.figure(figsize=(12.5, 8.4))
    text = lambda x, y, size, **kw: fig.text(x, y, "", fontsize=size, va="top", **kw)
    state = text(0.03, 0.985, 15, fontweight="bold")
    fig.text(0.03, 0.915, "SỐ NGƯỜI ƯỚC LƯỢNG (thô, theo mẫu đã học)", fontsize=11, va="top")
    big = text(0.03, 0.89, 66, fontweight="bold")
    note = text(0.03, 0.70, 10)
    trained = text(0.03, 0.655, 10)
    message = text(0.03, 0.615, 11, color="navy")

    ax_s = fig.add_axes([0.54, 0.60, 0.44, 0.33])
    ax_s.set(title="Mẫu đã học (mỗi chấm một cửa sổ 5 s)", xlabel=counting.FEATURE_NAMES[0],
             ylabel=counting.FEATURE_NAMES[3])
    dots = {k: ax_s.scatter([], [], s=10, color=COLORS[k], label=f"{k} người", alpha=0.6) for k in LEVELS}
    now_dot = ax_s.scatter([], [], s=140, marker="*", color="black", label="hiện tại", zorder=5)
    ax_s.legend(loc="best", fontsize=8)

    ax_e = fig.add_axes([0.06, 0.27, 0.92, 0.17])
    (line_e,) = ax_e.step([], [], where="post", color="tab:blue")
    ax_e.set(title="Ước lượng số người (5 phút gần nhất)", xlim=(-300, 0), ylim=(-0.5, 3.5))
    ax_e.set_yticks(LEVELS)
    ax_m = fig.add_axes([0.06, 0.08, 0.92, 0.13])
    (line_m,) = ax_m.plot([], [], color="tab:red")
    ax_m.set(title="log10 dao động (5 phút gần nhất)", xlim=(-300, 0))
    fig.text(0.97, 0.004, "Ước lượng thô, không dùng cho an toàn hay y tế.", fontsize=8, color="gray", ha="right")

    buttons = []
    for i, k in enumerate(LEVELS):
        b = Button(fig.add_axes([0.03 + 0.115 * i, 0.50, 0.105, 0.05]), f"Học {k} người")
        b.on_clicked(lambda e, k=k: app.start_learning(k))
        buttons.append(b)
    b_clear = Button(fig.add_axes([0.03 + 0.115 * 4, 0.50, 0.105, 0.05]), "Xóa mẫu")
    b_clear.on_clicked(lambda e: app.clear_model())

    closed = threading.Event()
    fig.canvas.mpl_connect("close_event", lambda e: closed.set())
    if not snapshot:
        plt.show(block=False)

    def redraw():
        state.set_text(app.state())
        state.set_color("navy" if app.learn else "black")
        shown = app.estimate is not None and not app.learn
        big.set_text(f"{app.estimate} người" if shown else "--")
        big.set_color("black" if shown and app.margin >= 0.3 else "darkgray")
        note.set_text(f"Độ rõ {app.margin:.2f}: gần 0 nghĩa là nằm giữa hai mức, số này dễ nhảy." if shown else
                      "Học 0 người là không ai trong phòng; các mức còn lại là cử động tự nhiên.")
        trained.set_text("Mẫu đã học   " + app.trained_text() +
                         (f"   |   tự kiểm: đúng {100 * app.holdout:.0f}%" if app.holdout is not None else ""))
        message.set_text(app.message)
        allrows = [r for r in app.model.rows.values() if len(r)]
        for k in LEVELS:
            r = app.model.rows.get(k)
            dots[k].set_offsets(np.c_[r[:, 0], r[:, 3]] if r is not None and len(r) else np.empty((0, 2)))
        if app.feat is not None:
            now_dot.set_offsets([[app.feat[0], app.feat[3]]])
        pts = np.vstack(allrows + ([app.feat[None]] if app.feat is not None else [])) if (allrows or app.feat is not None) else None
        if pts is not None:
            pad = lambda lo, hi: (lo - 0.05 * (hi - lo) - 1e-3, hi + 0.05 * (hi - lo) + 1e-3)
            ax_s.set_xlim(*pad(pts[:, 0].min(), pts[:, 0].max()))
            ax_s.set_ylim(*pad(pts[:, 3].min(), pts[:, 3].max()))
        e = np.array(app.est_hist, dtype=float)
        line_e.set_data((np.arange(len(e)) - len(e) + 1) * STEP, e)
        m = np.array(app.motion_hist, dtype=float)
        line_m.set_data((np.arange(len(m)) - len(m) + 1) * STEP, m)
        if np.isfinite(m).any():
            ax_m.set_ylim(np.nanmin(m) - 0.1, np.nanmax(m) + 0.1)

    last = 0
    while time.time() < deadline and not closed.is_set() and not app.reader.error:
        app.pump()
        if snapshot:
            time.sleep(0.02)
            continue
        if time.time() - last > 0.2:
            last = time.time()
            redraw()
        plt.pause(0.02)
    if snapshot:
        redraw()
        fig.savefig(snapshot, dpi=100)
        print("Đã lưu ảnh", snapshot)


def parse_levels(text):
    try:
        levels = [int(x) for x in text.split(",") if x.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError("dạng đúng: 0,1,2,3")
    if any(k < 0 or k > 9 for k in levels):
        raise argparse.ArgumentTypeError("số người từ 0 đến 9")
    return levels


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="cổng COM của bộ thu (bỏ trống để tự tìm)")
    ap.add_argument("--learn", type=parse_levels, default=[], dest="learn_list",
                    help="chạy lần lượt các lượt học, ví dụ 0,1,2,3")
    ap.add_argument("--learn-delay", type=float, default=8, help="giây để vào vị trí trước mỗi lượt học")
    ap.add_argument("--learn-seconds", type=float, default=30, help="giây ghi mẫu mỗi lượt học (tối thiểu 15)")
    ap.add_argument("--model", default=str(Path(__file__).resolve().parent / "logs" / "people_model.json"))
    ap.add_argument("--headless", action="store_true", help="chỉ in chữ")
    ap.add_argument("--seconds", type=float, help="tự dừng sau số giây này")
    ap.add_argument("--record", help="lưu CSI thô ra file .npz")
    ap.add_argument("--snapshot", help="không mở cửa sổ, lưu ảnh cuối ra PNG (cần --seconds)")
    ap.add_argument("--log-dir", default=str(Path(__file__).resolve().parent / "logs"))
    args = ap.parse_args()
    args.breath, args.cal_delay, args.cal_seconds = False, 0, 0
    if args.snapshot and not args.seconds:
        ap.error("--snapshot cần --seconds")
    if args.learn_seconds < 15:
        ap.error("--learn-seconds tối thiểu 15")
    port = args.port or monitor.find_receiver()
    if not port:
        sys.exit("Không tìm thấy bộ thu. Cắm cổng USB-UART của bo S3 rồi thử lại, hoặc chỉ định --port.")
    try:
        reader = monitor.Reader(port)
    except serial.SerialException as e:
        sys.exit(f"Không mở được {port}: {e}\nĐóng chương trình khác đang giữ cổng (monitor.py, Serial Monitor).")
    print("Đang đọc", port)
    reader.start()
    app = PeopleApp(args, reader)
    deadline = time.time() + args.seconds if args.seconds else float("inf")
    try:
        if args.headless:
            monitor.run_headless(app, deadline)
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
