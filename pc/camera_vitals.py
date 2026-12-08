"""Hình camera kèm nhịp tim, nhịp thở lấy từ 2 ESP (THỬ NGHIỆM, không dùng cho y tế).

    python camera_vitals.py                  # webcam 0, tự tìm bộ thu
    python camera_vitals.py --source 1       # camera khác, hoặc đường dẫn video / rtsp://...
    python camera_vitals.py --demo           # không cần ESP: số MÔ PHỎNG, có đóng dấu trên hình

Phím: q thoát, c đo nền lại.
"""
import argparse
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np

import app_sender
import csi_core as core
import monitor
import vitals

GREEN, GRAY, RED, WHITE, CYAN = (80, 220, 80), (150, 150, 150), (60, 60, 230), (255, 255, 255), (230, 200, 60)


def text(img, s, xy, scale=0.7, color=WHITE, thick=2):
    cv2.putText(img, s, xy, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick, cv2.LINE_AA)


def draw_wave(img, data, box, color):
    x0, y0, w, h = box
    cv2.rectangle(img, (x0, y0), (x0 + w, y0 + h), (60, 80, 60), 1)
    if not data or len(data[0]) < 2:
        return
    t, v = np.asarray(data[0]), np.clip(np.asarray(data[1]) / 3.5, -1, 1)
    xs = x0 + (t - t[0]) / (t[-1] - t[0] + 1e-9) * w
    ys = y0 + h / 2 - v * h / 2
    cv2.polylines(img, [np.int32(np.c_[xs, ys])], False, color, 2, cv2.LINE_AA)


def overlay(frame, s):
    """s: dict(state, heart, heart_ok, breath, breath_ok, wave, demo)."""
    h, w = frame.shape[:2]
    panel = frame[h - 190:h].copy()
    frame[h - 190:h] = (panel * 0.35).astype(np.uint8)
    fmt = lambda v: "--" if v is None else f"{v:.0f}"
    text(frame, "Nhip tim", (20, h - 155), 0.7)
    text(frame, fmt(s["heart"]), (20, h - 95), 2.0, GREEN if s["heart_ok"] else GRAY, 4)
    text(frame, "Nhip tho", (230, h - 155), 0.7)
    text(frame, fmt(s["breath"]), (230, h - 95), 2.0, CYAN if s["breath_ok"] else GRAY, 4)
    text(frame, s["state"], (20, h - 55), 0.6)
    text(frame, "Thu nghiem, khong dung cho y te. Xam = tin hieu yeu.", (20, h - 20), 0.5, GRAY, 1)
    draw_wave(frame, s["wave"], (440, h - 175, w - 460, 110), GREEN if s["heart_ok"] else GRAY)
    text(frame, "Song WiFi da loc (khong phai dien tim)", (440, h - 45), 0.45, GRAY, 1)
    if s["demo"]:
        cv2.rectangle(frame, (0, 0), (w, 56), RED, -1)
        text(frame, "DU LIEU MO PHONG - KHONG PHAI SO DO THAT", (20, 38), 0.9)
    return frame


def demo_state():
    now = time.time()
    t = np.linspace(-10, 0, 250)
    return dict(state="Che do trinh dien", heart=74 + 3 * math.sin(now / 7), heart_ok=True,
                breath=15 + math.sin(now / 11), breath_ok=True,
                wave=(t, 2 * np.sin(2 * np.pi * 1.23 * (t + now))), demo=True)


def real_state(app):
    d = app.detector
    if app.rate < 20:
        state = "Khong co tin hieu tu ESP"
    elif not d.calibrated:
        state = "Dang do nen: ngoi yen"
    else:
        state = "Co cu dong: ngoi yen" if d.moving else "Dang yen"
    return dict(state=state, heart=app.heart_bpm, heart_ok=app.heart_conf >= core.HEART_CLEAR,
                breath=app.breath_bpm, breath_ok=app.breath_strong, wave=app.wave(), demo=False)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="0", help="số webcam, tệp video, rtsp://, hoặc none (nền đen)")
    ap.add_argument("--port", help="cổng COM của bộ thu")
    ap.add_argument("--demo", action="store_true", help="số mô phỏng, không cần ESP, không ghi nhật ký")
    ap.add_argument("--snapshot", help="lưu một khung ra PNG rồi thoát")
    ap.add_argument("--log-dir", default=str(Path(__file__).resolve().parent / "logs"))
    ap.add_argument("--send", action="store_true", help="gửi số lên app VieGrand (cần khoá, xem app_sender.py)")
    ap.add_argument("--config", help="config.json của ViegrandROI để đọc khoá")
    ap.add_argument("--device-id", default="wifi-csi-1")
    args = ap.parse_args()

    sender = None
    if args.send:
        key = app_sender.load_key(args.config)
        if not key:
            sys.exit("--send cần biến môi trường ALERT_API_KEY hoặc --config trỏ tới config.json có alert_key.")
        sender = app_sender.Sender(key)

    cap = None
    if args.source != "none":
        src = int(args.source) if args.source.isdigit() else args.source
        cap = cv2.VideoCapture(src, cv2.CAP_DSHOW) if isinstance(src, int) and sys.platform == "win32" \
            else cv2.VideoCapture(src)
        if not cap.isOpened():
            sys.exit(f"Không mở được camera/video: {args.source}")

    app = reader = None
    if not args.demo:
        port = args.port or monitor.find_receiver()
        if not port:
            sys.exit("Không tìm thấy bộ thu. Cắm bo S3, hoặc chạy thử giao diện bằng --demo.")
        reader = monitor.Reader(port)
        reader.start()
        app = vitals.VitalsApp(argparse.Namespace(cal_delay=10, cal_seconds=20, record=None, headless=False,
                                                  breath=True, log_dir=args.log_dir), reader)
    try:
        while True:
            if app:
                app.pump()
                if reader.error:
                    print("Lỗi serial:", reader.error)
                    break
            ok, frame = cap.read() if cap else (True, np.zeros((720, 1280, 3), np.uint8))
            if not ok:
                break
            frame = cv2.resize(frame, (1280, 720))
            s = demo_state() if args.demo else real_state(app)
            overlay(frame, s)
            if sender and (args.demo or app.rate >= 20):  # mất tín hiệu thì ngừng gửi để app báo mất tín hiệu
                sender.offer(app_sender.payload(args.device_id, s, bool(app and app.detector.moving)))
            if args.snapshot:
                cv2.imwrite(args.snapshot, frame)
                break
            cv2.imshow("VieGrand - camera + nhip tim", frame)
            key = cv2.waitKey(15) & 0xFF
            if key == ord("q") or cv2.getWindowProperty("VieGrand - camera + nhip tim", cv2.WND_PROP_VISIBLE) < 1:
                break
            if key == ord("c") and app:
                app.start_calibration(10)
    finally:
        if cap:
            cap.release()
        cv2.destroyAllWindows()
        if app:
            app.finish()
            reader.close()


if __name__ == "__main__":
    main()
