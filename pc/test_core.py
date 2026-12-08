"""Kiểm csi_core bằng dữ liệu TỔNG HỢP (không cần mạch).  Chạy:  python test_core.py"""
import binascii
import struct

import numpy as np

import csi_core as core

rng = np.random.default_rng(1)


def make_frame(seq, csi, flags=2):
    body = struct.pack("<IIbbBBH", seq, seq * 10000, -40, -97, 11, flags, len(csi)) + csi.tobytes()
    head = struct.pack("<BBH", 1, 1, len(body))
    return core.SYNC + head + body + struct.pack("<H", binascii.crc_hqx(head + body, 0xFFFF))


def test_parser():
    csi = rng.integers(-60, 60, 256).astype(np.int8)
    good = make_frame(7, csi)
    bad = bytearray(make_frame(8, csi))
    bad[40] ^= 0x55
    stream = b"\x00rac\n# dong thong ke\n" + good + bytes(bad) + b"# hai\n" + make_frame(9, csi) + b"xyz"
    p, got = core.FrameParser(), []
    i = 0
    while i < len(stream):
        n = int(rng.integers(1, 40))
        got += p.feed(stream[i:i + n])
        i += n
    frames = [v for k, v in got if k == "csi"]
    assert [f["seq"] for f in frames] == [7, 9], frames
    assert np.array_equal(frames[0]["csi"], csi)
    assert [v for k, v in got if k == "text"] == ["# dong thong ke", "# hai"], got
    assert p.crc_errors == 1
    assert len(core.amplitude(frames[0])) == 108
    print("OK  giải khung: dữ liệu cắt vụn, rác, 1 khung hỏng CRC")


BASE = 1 + 0.2 * np.sin(np.linspace(0, 9, 108))


def packet(t, motion=0.0, breath_hz=None):
    a = BASE + rng.normal(0, 0.03, 108)
    if motion:
        a += motion * np.sin(2 * np.pi * 1.3 * t + np.linspace(0, 12, 108))
    if breath_hz:
        depth = np.where(np.arange(108) % 7 == 0, 0.04, 0.005)
        a += depth * np.sin(2 * np.pi * breath_hz * t)
    return a


def test_detector():
    h, d, seq = core.History(), core.Detector(), 0

    def run(seconds, motion, fn):
        nonlocal seq
        states = []
        for _ in range(int(seconds / d.STEP)):
            for _ in range(25):
                h.add(seq, packet(seq / 100, motion))
                seq += 1
            fn(h)
            states.append(d.moving)
        return states

    run(30, 0, d.collect)
    assert d.finish_calibration()
    assert not any(run(60, 0, d.update))
    moving = run(10, 0.15, d.update)
    assert all(moving[8:]), moving
    after = run(10, 0, d.update)
    assert not any(after[16:]), after
    print("OK  phát hiện: 60 s yên không báo nhầm, bật khi dao động, tắt khi hết")
    clean = d.thr_on
    d.reset()
    run(20, 0, d.collect)
    run(10, 0.15, d.collect)  # có người lỡ đi lại 1/3 thời gian hiệu chuẩn
    assert d.finish_calibration()
    assert d.disturbed > 0.2 and d.thr_on < clean * 1.2, (d.disturbed, d.thr_on, clean)
    assert run(10, 0.15, d.update)[-1]
    print("OK  hiệu chuẩn bị nhiễu 1/3 thời gian: ngưỡng không bị kéo lên, có cảnh báo")


def breath_trial(breath_hz, drift=0.0):
    t = np.arange(3000) / 100
    a = np.stack([packet(x, breath_hz=breath_hz) for x in t])
    if drift:
        a += np.cumsum(rng.normal(0, drift, a.shape), axis=0)
    return core.breathing_estimate(t, a)


def test_breath():
    for hz in (0.17, 0.25, 0.37):
        bpm, conf = breath_trial(hz)
        assert bpm and abs(bpm - hz * 60) < 1.0, (hz, bpm, conf)
    print("OK  nhịp thở: tìm đúng tín hiệu sin tổng hợp 10, 15, 22 lần/phút")
    for name, drift in (("nhiễu trắng", 0.0), ("nhiễu trôi chậm", 0.002)):
        results = [breath_trial(None, drift) for _ in range(100)]
        false = sum(r[0] is not None for r in results)
        conf = np.array([r[1] for r in results])
        print(f"    chỉ có {name}: báo số nhầm {false}/100, độ tin lớn nhất {conf.max():.2f}")


def test_heart():
    t = np.arange(2000) / 100
    for hz in (1.0, 1.25, 1.6):
        a = np.stack([packet(x) for x in t])
        a += np.where(np.arange(108) % 5 == 0, 0.01, 0.002) * np.sin(2 * np.pi * hz * t)[:, None]
        r = core.heart_estimate(t, a)
        assert abs(r["bpm"] - hz * 60) < 3 and r["confidence"] >= core.HEART_CLEAR, (hz, r["bpm"], r["confidence"])
    print("OK  nhịp tim: tìm đúng sóng sin giả 60, 75, 96 nhịp/phút")
    results = [core.heart_estimate(t, np.stack([packet(x) for x in t])) for _ in range(60)]
    bpm = np.array([r["bpm"] for r in results])
    conf = np.array([r["confidence"] for r in results])
    assert conf.max() < core.HEART_CLEAR
    print(f"    CHỈ có nhiễu vẫn ra số: {bpm.min():.0f} đến {bpm.max():.0f} nhịp/phút, "
          f"độ tin lớn nhất {conf.max():.2f} (ngưỡng 'có đỉnh rõ' {core.HEART_CLEAR})")


def test_wave():
    t = np.arange(2000) / 100
    a = np.stack([packet(x) for x in t])
    a += np.where(np.arange(108) % 5 == 0, 0.02, 0.004) * np.sin(2 * np.pi * 1.2 * t)[:, None]
    p = core.wave_projection(t, a, "tim")
    rel, w = core.wave(t, a, p, seconds=10.0, trim=0.4)
    ref = np.sin(2 * np.pi * 1.2 * (rel + t[-1] - 0.4))
    r = abs(np.corrcoef(w, ref)[0, 1])
    assert 9 < rel[-1] - rel[0] <= 10.01 and r > 0.9, (rel[0], rel[-1], r)
    again = core.wave_projection(t, a, "tim", previous=p)
    assert np.dot(again["weights"], p["weights"]) > 0
    noise = np.stack([packet(x) for x in t])
    _, wn = core.wave(t, noise, core.wave_projection(t, noise, "tim"), seconds=10.0, trim=0.4)
    print(f"OK  khung sóng: bám sóng sin giả (tương quan {r:.2f})")
    print(f"    CHỈ có nhiễu thì khung vẫn uốn lượn, biên độ {wn.std():.1f} so với {w.std():.1f} khi có tín hiệu")
    t = np.arange(3000) / 100
    a = np.stack([packet(x, breath_hz=0.2) for x in t])
    rel, w = core.wave(t, a, core.wave_projection(t, a, "tho"), seconds=28.0, trim=1.0)
    r = abs(np.corrcoef(w, np.sin(2 * np.pi * 0.2 * (rel + t[-1] - 1.0)))[0, 1])
    assert r > 0.9, r
    bpm, _ = core.breathing_estimate(t, a, weak=True)
    assert abs(bpm - 12) < 1, bpm
    print(f"OK  sóng thở: bám sóng sin giả 12 lần/phút (tương quan {r:.2f})")


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    test_parser()
    test_detector()
    test_breath()
    test_heart()
    test_wave()
