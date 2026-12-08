"""Màn hình chỉ có NHỊP THỞ và NHỊP TIM, dùng 2 ESP. Cả hai đều THỬ NGHIỆM.

    python vitals.py

Ngồi giữa hai bo, không cần ra khỏi phòng: 10 s ngồi vào chỗ, 20 s đo nền khi đang ngồi yên.
KHÔNG dùng cho y tế hay cấp cứu. Sóng vẽ ra là tín hiệu WiFi đã lọc, KHÔNG PHẢI điện tâm đồ.
"""
import threading
import time

import numpy as np

import csi_core as core
import dashboard
from dashboard import PACE_PER_MIN


class VitalsApp(dashboard.DashApp):
    WEAK_BREATH = True
    CAL_PROMPT = "Ngồi vào chỗ giữa hai bo trong {delay:.0f} s, rồi ngồi yên {seconds:.0f} s để đo nền."
    CAL_RETRY = "Nên đo nền lại và ngồi yên hơn."

    def reset_metrics(self):
        super().reset_metrics()
        self.breath_proj = None

    def update_breath(self):
        super().update_breath()
        win = self.history.window(core.BREATH_WINDOW)
        if win is not None:
            self.breath_proj = core.wave_projection(*win, "tho", previous=self.breath_proj)

    def breath_wave(self):
        win = self.history.window(core.BREATH_WINDOW)
        if win is None or self.rate < 20 or self.breath_proj is None:
            return None
        return core.wave(*win, self.breath_proj, seconds=28.0, trim=1.0)

    def state(self):
        now, d = time.time(), self.detector
        if self.rate < 20:
            return "KHÔNG CÓ TÍN HIỆU (kiểm tra bộ phát)"
        if now < self.cal_from:
            return f"Ngồi vào chỗ: còn {self.cal_from - now:.0f} s"
        if not d.calibrated:
            return f"Đo nền, ngồi yên: còn {max(0, self.cal_to - now):.0f} s"
        return "CÓ CỬ ĐỘNG, giữ yên" if d.moving else "ĐANG YÊN"

    def progress(self):
        if not self.detector.calibrated or self.rate < 20:
            return ""
        parts = []
        for name, need in (("nhịp tim", core.HEART_WINDOW), ("nhịp thở", core.BREATH_WINDOW)):
            if not self.quiet_for(need)[0]:
                filled = len(self.moving_log) * core.Detector.STEP
                left = max(need - self.quiet_streak, need - filled, 1)
                parts.append(f"{name}: giữ yên thêm khoảng {left:.0f} s")
        text = "   |   ".join(parts) if parts else "đủ thời gian yên, đang đo"
        if getattr(self.detector, "disturbed", 0) > 0.2:
            text += "\nLúc đo nền có nhiều cử động: nên bấm 'Đo nền lại'."
        return text

    def finish(self):
        self.labels.clear()  # nhãn "phòng trống" không có nghĩa ở màn hình này
        super().finish()


def run_gui(app, deadline, snapshot):
    import matplotlib
    if snapshot:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.widgets import Button, TextBox

    fig = plt.figure(figsize=(12.5, 8.6))
    text = lambda x, y, size, **kw: fig.text(x, y, "", fontsize=size, va="top", **kw)
    state = text(0.03, 0.985, 16, fontweight="bold")
    progress = text(0.03, 0.945, 10, color="navy")
    fig.text(0.03, 0.885, "NHỊP THỞ (thử nghiệm)", fontsize=11, va="top")
    breath = text(0.03, 0.855, 40, fontweight="bold")
    breath_note = text(0.03, 0.765, 10)
    fig.text(0.50, 0.885, "NHỊP TIM: THỬ NGHIỆM, CHƯA TIN ĐƯỢC", fontsize=11, va="top", color="crimson")
    heart = text(0.50, 0.855, 40, fontweight="bold")
    heart_note = text(0.50, 0.765, 10)
    overlay = fig.add_axes([0, 0, 1, 1], zorder=-1)
    overlay.axis("off")
    pacer = overlay.scatter([0.90], [0.91], s=[0], transform=overlay.transAxes, color="tab:blue", alpha=0.5)

    def monitor_axes(rect, seconds, title, color):
        ax = fig.add_axes(rect)
        ax.set_facecolor("black")
        ax.set_title(title, fontsize=10, color="black")
        ax.set(xlim=(-seconds, 0), ylim=(-3.5, 3.5))
        ax.set_xticks(np.arange(-seconds, 0.1, 2 if seconds > 15 else 1))
        ax.set_yticks(np.arange(-3, 4, 1))
        ax.tick_params(labelleft=False, labelsize=9)
        ax.grid(color="#14532d", linewidth=0.8)
        (line,) = ax.plot([], [], color=color, linewidth=2)
        note = ax.text(0.008, 0.95, "", transform=ax.transAxes, va="top", fontsize=10, color="gray")
        return line, note

    breath_line, breath_cap = monitor_axes([0.03, 0.455, 0.945, 0.24], 28,
                                           "Sóng thở: tín hiệu WiFi lọc 0,1-0,5 Hz (28 s)", "cyan")
    heart_line, heart_cap = monitor_axes([0.03, 0.175, 0.945, 0.22], 10,
                                         "Sóng dải tim: tín hiệu WiFi lọc 0,8-2 Hz (10 s). KHÔNG PHẢI ĐIỆN TÂM ĐỒ", "lime")
    refs = text(0.03, 0.14, 10)
    session = text(0.45, 0.14, 12, color="navy")
    fig.text(0.97, 0.004, "Không dùng cho y tế hay cấp cứu.", fontsize=8, color="gray", ha="right")

    b_cal = Button(fig.add_axes([0.03, 0.025, 0.12, 0.05]), "Đo nền lại")
    b_pulse = Button(fig.add_axes([0.16, 0.025, 0.15, 0.05]), "Đếm mạch 60 s")
    b_breath = Button(fig.add_axes([0.32, 0.025, 0.21, 0.05]), f"Thở theo nhịp {PACE_PER_MIN}/phút")
    box = TextBox(fig.add_axes([0.74, 0.025, 0.08, 0.05]), "Số mạch đếm trong 60 s: ")
    b_cal.on_clicked(lambda e: app.start_calibration(app.args.cal_delay))
    b_pulse.on_clicked(lambda e: app.start_session("mach"))
    b_breath.on_clicked(lambda e: app.start_session("tho"))

    def submit(value):
        if app.submit_count(value):
            box.set_val("")

    box.on_submit(submit)
    closed = threading.Event()
    fig.canvas.mpl_connect("close_event", lambda e: closed.set())
    if not snapshot:
        plt.show(block=False)

    def redraw():
        d = app.detector
        state.set_text(app.state())
        state.set_color("crimson" if d.moving else "black")
        progress.set_text(app.progress())
        breath.set_text(app.vital_text(app.breath_bpm) + " lần/phút")
        breath.set_color("black" if app.breath_strong else "darkgray")
        breath_note.set_text(app.breath_note)
        heart.set_text(app.vital_text(app.heart_bpm) + " nhịp/phút")
        heart.set_color("black" if app.heart_conf >= core.HEART_CLEAR else "darkgray")
        heart_note.set_text(app.heart_note)
        refs.set_text("So với đếm tay / nhịp mẫu:\n" + app.reference_summary())
        session.set_text(app.session_text())
        s = app.session
        if s and s["kind"] == "tho" and not s["done"]:
            phase = (time.time() - s["t0"]) * PACE_PER_MIN / 60
            pacer.set_sizes([300 + 4000 * (0.5 - 0.5 * np.cos(2 * np.pi * phase))])
        else:
            pacer.set_sizes([0])
        still = d.calibrated and not d.moving
        for line, cap, data, good, need, color in (
                (breath_line, breath_cap, app.breath_wave(), app.breath_strong, core.BREATH_WINDOW, "cyan"),
                (heart_line, heart_cap, app.wave(), app.heart_conf >= core.HEART_CLEAR, core.HEART_WINDOW, "lime")):
            line.set_data(*(data if data else ([], [])))
            if not data:
                cap.set_text(f"đang gom {need:.0f} s dữ liệu")
                cap.set_color("gray")
                continue
            if not still or not app.quiet_for(need)[0]:
                label, shade = "có cử động trong đoạn này: sóng bị cử động chi phối", "orange"
            elif good:
                label, shade = "có một nhịp nổi trội (chưa kiểm chứng)", color
            else:
                label, shade = "không có nhịp nổi trội: phần lớn là nhiễu", "#7f9f8f"
            cap.set_text(label)
            cap.set_color(shade)
            line.set_color(shade)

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


if __name__ == "__main__":
    dashboard.main(VitalsApp, run_gui, cal_delay=10, cal_seconds=20, doc=__doc__)
