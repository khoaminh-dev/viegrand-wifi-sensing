"""Kiểm đếm người bằng dữ liệu TỔNG HỢP (không cần mạch).  python test_people.py

Mô hình giả: mỗi người cộng một nhiễu đa đường cử động theo dạng riêng. Bài kiểm này chỉ chứng minh
đường ống chạy đúng (đặc trưng, học, lưu, đếm), KHÔNG chứng minh đếm đúng người thật trong phòng thật.
"""
import argparse
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np

import counting
import csi_core as core
import monitor
import people
from test_core import make_frame
from test_dashboard import BASE, Clock, FakeReader

rng = np.random.default_rng(11)
SUB = 128


class Crowd:
    """n người giả, mỗi người một tần số, độ lệch pha theo sóng mang con và nhịp bùng/lặng riêng."""

    def __init__(self, n):
        self.p = [dict(f=rng.uniform(0.4, 1.8), phi=rng.uniform(0, 6.3), c=rng.uniform(0.05, 0.4),
                       g=rng.uniform(0.05, 0.3), psi=rng.uniform(0, 6.3), amp=rng.uniform(0.06, 0.12))
                  for _ in range(n)]

    def signal(self, t):
        k = np.arange(SUB)
        out = np.zeros(SUB)
        for p in self.p:
            env = 0.5 + 0.5 * np.sin(2 * np.pi * p["g"] * t + p["psi"])
            out += p["amp"] * env * np.sin(2 * np.pi * p["f"] * t + p["phi"] + p["c"] * k)
        return out


def frame(seq, crowd):
    a = BASE + rng.normal(0, 0.03, SUB) + crowd.signal(seq / 100)
    csi = np.zeros(256, np.int8)
    csi[1::2] = np.clip(np.round(40 * a), -127, 127)
    return make_frame(seq, csi)


def test_model():
    rows = {k: rng.normal([k * 0.5, 0.5, 0.3, 0.6], 0.05, (60, 4)) for k in (0, 1, 2)}
    m = counting.CountModel()
    for k, r in rows.items():
        m.set_rows(k, r)
    assert m.ready and m.holdout() > 0.9
    assert [m.predict(np.array([k * 0.5, 0.5, 0.3, 0.6]))[0] for k in (0, 1, 2)] == [0, 1, 2]
    path = Path(tempfile.mkdtemp()) / "m.json"
    m.save(path)
    other = counting.CountModel()
    assert other.load(path) and other.classes == [0, 1, 2]
    assert other.predict(np.array([0.5, 0.5, 0.3, 0.6]))[0] == 1
    path.write_text("{hỏng", encoding="utf-8")
    assert not counting.CountModel().load(path)
    print("OK  mô hình: học, đoán, tự kiểm, lưu và đọc lại, tệp hỏng không làm sập")


def test_app():
    clock = Clock()
    monitor.time = people.time = clock
    reader, seq, crowd = FakeReader(), 0, Crowd(0)
    tmp = tempfile.mkdtemp()
    args = argparse.Namespace(cal_delay=0, cal_seconds=0, record=None, headless=False, breath=False, log_dir=tmp,
                              model=str(Path(tmp) / "model.json"), learn_delay=3, learn_seconds=25, learn_list=[0, 1, 2, 3])
    app = people.PeopleApp(args, reader)

    def run(seconds):
        nonlocal seq
        for _ in range(int(seconds * 4)):
            reader.chunks.put(b"".join(frame(seq + i, crowd) for i in range(25)))
            seq += 25
            clock.now += 0.25
            app.pump()

    run(6)  # gom tín hiệu
    assert app.state().startswith("Chuẩn bị học 0") or app.learn, app.state()
    for n in (0, 1, 2, 3):  # lần lượt từng lượt học, mỗi lượt là nhóm người MỚI
        while app.learn and app.learn["k"] != n:
            run(1)
        crowd = Crowd(n)
        while app.learn and app.learn["k"] == n:
            run(1)
    assert app.model.classes == [0, 1, 2, 3], app.model.classes
    hold = app.holdout
    print(f"OK  học 4 lượt: {app.trained_text()}, tự kiểm {100 * hold:.0f}%")
    assert Path(args.model).exists() and hold > 0.5
    hits = {}
    for n in (0, 1, 2, 3, 2, 1, 0):  # nhóm người mới hoàn toàn so với lúc học
        crowd = Crowd(n)
        run(8)
        votes = Counter()
        for _ in range(40):
            run(0.25)
            votes[app.estimate] += 1
        hits.setdefault(n, []).append(votes.most_common(1)[0][0])
    print("    ước lượng theo từng nhóm (đúng, các lần thử):", {n: v for n, v in hits.items()})
    right = sum(v == n for n, vs in hits.items() for v in vs)
    total = sum(len(vs) for vs in hits.values())
    print(f"    đúng {right}/{total} nhóm giả mới")
    assert hits[0][0] == 0 and right >= total * 0.5
    app.finish()
    # mẫu đã lưu dùng lại được ở lần chạy sau
    again = people.PeopleApp(argparse.Namespace(**{**vars(args), "learn_list": []}), reader)
    assert again.loaded and again.model.ready and again.holdout is not None
    again.finish()
    app.clear_model()
    assert not app.model.ready and not Path(args.model).exists()
    print("OK  dùng lại mẫu đã lưu, xóa mẫu")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    test_model()
    test_app()
