"""Giải khung serial, tiền xử lý CSI, phát hiện chuyển động, ước lượng nhịp thở (thử nghiệm)."""
import binascii
import struct
from collections import deque

import numpy as np

SYNC = b"\xA5\x5A\xC5\x1A"
TX_RATE_HZ = 100
MAX_PAYLOAD = 14 + 384


class FrameParser:
    """Tách luồng serial thành khung CSI và dòng chữ."""

    def __init__(self):
        self.buf = bytearray()
        self.text = bytearray()
        self.crc_errors = 0

    def feed(self, data):
        self.buf += data
        out = []
        while True:
            i = self.buf.find(SYNC)
            if i < 0:
                # giữ lại 3 byte cuối vì có thể là đầu của SYNC
                keep = 3
                if len(self.buf) > keep:
                    self._text(self.buf[:-keep], out)
                    del self.buf[:-keep]
                break
            if i:
                self._text(self.buf[:i], out)
                del self.buf[:i]
            if len(self.buf) < 8:
                break
            ver, ftype, length = struct.unpack_from("<BBH", self.buf, 4)
            if ver != 1 or ftype != 1 or not 14 <= length <= MAX_PAYLOAD:
                del self.buf[:1]
                continue
            total = 8 + length + 2
            if len(self.buf) < total:
                break
            (crc,) = struct.unpack_from("<H", self.buf, 8 + length)
            if binascii.crc_hqx(bytes(self.buf[4:8 + length]), 0xFFFF) != crc:
                self.crc_errors += 1
                del self.buf[:1]
                continue
            seq, rx_us, rssi, noise, channel, flags, n = struct.unpack_from("<IIbbBBH", self.buf, 8)
            if n == length - 14:
                csi = np.frombuffer(bytes(self.buf[22:22 + n]), dtype=np.int8)
                out.append(("csi", dict(seq=seq, rx_us=rx_us, rssi=rssi, noise=noise,
                                        channel=channel, flags=flags, csi=csi)))
            del self.buf[:total]
        return out

    def _text(self, chunk, out):
        self.text += chunk
        while b"\n" in self.text:
            line, _, rest = self.text.partition(b"\n")
            self.text = bytearray(rest)
            j = line.rfind(b"# ")  # rác của khung hỏng có thể dính trước dòng chữ
            if j >= 0:
                out.append(("text", line[j:].decode("ascii", "replace").strip()))
        if len(self.text) > 500:
            del self.text[:-500]


def valid_mask(n_sub):
    """Sóng mang con có tín hiệu, HT20, mỗi đoạn 64 xếp theo thứ tự 0..31, -32..-1.

    Đoạn đầu là L-LTF (|k| 1..26), đoạn sau là HT-LTF (|k| 1..28).
    """
    k = np.r_[np.arange(32), np.arange(-32, 0)]
    masks = []
    for seg in range(n_sub // 64):
        limit = 26 if seg == 0 else 28
        masks.append((np.abs(k) >= 1) & (np.abs(k) <= limit))
    return np.concatenate(masks) if masks else np.ones(n_sub, bool)


def amplitude(frame):
    """Biên độ đã chuẩn hóa của các sóng mang con hợp lệ (trung bình mỗi đoạn = 1).

    Chuẩn hóa theo từng gói để bỏ thay đổi độ khuếch đại tự động của bộ thu.
    """
    raw = frame["csi"].astype(np.float32)
    n = len(raw) // 2
    if n < 64 or n % 64:
        return None
    amp = np.hypot(raw[0:2 * n:2], raw[1:2 * n:2])
    mask = valid_mask(n)
    if frame["flags"] & 1:  # 2 sóng mang con đầu không hợp lệ: chỉ số 0 là DC, chỉ số 1 lấy theo 2
        amp[1] = amp[2]
    parts = []
    order = np.r_[np.arange(32, 64), np.arange(32)]  # xếp lại theo tần số tăng dần: -32..31
    for seg in range(n // 64):
        a = amp[seg * 64:(seg + 1) * 64][order][mask[seg * 64:(seg + 1) * 64][order]]
        m = a.mean()
        if m <= 0:
            return None
        parts.append(a / m)
    return np.concatenate(parts)


class History:
    """Giữ biên độ gần đây, mốc thời gian lấy theo số thứ tự của bộ phát."""

    def __init__(self, seconds=45):
        self.maxlen = int(seconds * TX_RATE_HZ)
        self.t = deque(maxlen=self.maxlen)
        self.a = deque(maxlen=self.maxlen)

    def add(self, seq, amp):
        t = seq / TX_RATE_HZ
        if self.t and (t <= self.t[-1] or t - self.t[-1] > 10 or len(amp) != len(self.a[-1])):
            self.t.clear()  # bộ phát khởi động lại, mất tín hiệu lâu hoặc đổi dạng gói
            self.a.clear()
        self.t.append(t)
        self.a.append(amp)

    def window(self, seconds):
        """(t, A) của cửa sổ cuối; None nếu chưa đủ dài hoặc mất quá nửa số gói."""
        if not self.t or self.t[-1] - self.t[0] < seconds * 0.95:
            return None
        end = self.t[-1]
        n = 0
        for v in reversed(self.t):
            if end - v > seconds:
                break
            n += 1
        if n < seconds * TX_RATE_HZ * 0.5:
            return None
        size = len(self.t)
        t = np.array([self.t[i] for i in range(size - n, size)])
        a = np.stack([self.a[i] for i in range(size - n, size)])
        return t, a


def motion_score(a):
    """Độ dao động theo thời gian, lấy trung bình trên các sóng mang con."""
    if len(a) > 2:  # lọc trung vị 3 mẫu để bỏ gói lỗi đơn lẻ
        a = np.median(np.stack([a[:-2], a[1:-1], a[2:]]), axis=0)
    return float(a.std(axis=0).mean())


def profile_distance(a, profile):
    """Dạng phổ trung bình lệch bao nhiêu so với lúc phòng trống."""
    if a.shape[1] != len(profile):
        return float("nan")
    return float(np.abs(a.mean(axis=0) - profile).mean())


class Detector:
    MOTION_WINDOW = 1.0
    PROFILE_WINDOW = 3.0
    STEP = 0.25

    def __init__(self):
        self.reset()

    def reset(self):
        self.scores, self.profiles = [], []
        self.thr_on = self.thr_off = None
        self.profile = None
        self.profile_thr = None
        self.moving = False
        self.above = self.below = 0
        self.score = float("nan")
        self.distance = float("nan")

    @property
    def calibrated(self):
        return self.thr_on is not None

    def measure(self, history):
        win = history.window(self.MOTION_WINDOW)
        if win is None:
            self.score = float("nan")
            return False
        self.score = motion_score(win[1])
        long = history.window(self.PROFILE_WINDOW)
        if long is not None and self.profile is not None:
            self.distance = profile_distance(long[1], self.profile)
        return True

    def collect(self, history):
        """Gọi mỗi STEP giây trong lúc phòng trống."""
        if not self.measure(history):
            return
        self.scores.append(self.score)
        long = history.window(self.PROFILE_WINDOW)
        if long is not None:
            self.profiles.append(long[1].mean(axis=0))

    def finish_calibration(self):
        if len(self.scores) < 20 or len(self.profiles) < 10:
            return False
        s = np.array(self.scores)
        # Lấy "sàn yên" ở phân vị thấp, để người lỡ cử động lúc hiệu chuẩn không kéo ngưỡng lên.
        base = float(np.percentile(s, 25))
        spread = base - float(np.percentile(s, 5))
        self.thr_on = min(max(base * 1.6, base + 8 * spread), base * 2.2)
        self.thr_off = base + 0.6 * (self.thr_on - base)
        self.disturbed = float(np.mean(s > self.thr_on))  # tỉ phần thời gian hiệu chuẩn bị nhiễu
        n = len(self.profiles[-1])
        p = np.stack([x for x in self.profiles if len(x) == n])
        self.profile = np.median(p, axis=0)
        d = np.abs(p - self.profile).mean(axis=1)
        self.profile_thr = float(np.clip(np.percentile(d, 80) * 2.5, 0.08, 0.2))
        self.baseline = base
        return True

    def update(self, history):
        """Gọi mỗi STEP giây sau hiệu chuẩn."""
        if not self.measure(history):
            return
        self.above = self.above + 1 if self.score > self.thr_on else 0
        self.below = self.below + 1 if self.score < self.thr_off else 0
        if not self.moving and self.above >= 2:
            self.moving = True
        elif self.moving and self.below >= 8:
            self.moving = False

    def label(self):
        if self.moving:
            return "CO CHUYEN DONG"
        if np.isfinite(self.distance) and self.distance > self.profile_thr:
            return "YEN, nhung khac luc phong trong (nguoi ngoi yen? do vat bi doi?)"
        return "YEN, giong phong trong"


HEART_WINDOW = 20.0
HEART_BAND = (0.8, 2.0)       # Hz, tức 48-120 nhịp/phút
HEART_CLEAR = 0.45            # độ tin từ mức này mới coi là "có đỉnh rõ"; xem test_core.py


def heart_estimate(t, a, breath_hz=None, fs=20.0):
    """THỬ NGHIỆM, CHƯA KIỂM CHỨNG. Trả dict(bpm, confidence, freqs, spectrum) hoặc None.

    Lọc dải 0,8-2 Hz rồi lấy đỉnh phổ. Cách này LUÔN ra một con số, kể cả khi chỉ có nhiễu,
    nên phải đọc kèm độ tin; độ tin cao cũng chưa chứng minh đó là nhịp tim.
    """
    if t[-1] - t[0] < HEART_WINDOW * 0.95:
        return None
    n = int((t[-1] - t[0]) * fs) + 1
    idx = np.minimum(((t - t[0]) * fs).astype(int), n - 1)
    sums = np.zeros((n, a.shape[1]))
    np.add.at(sums, idx, a)
    count = np.bincount(idx, minlength=n)
    have = np.flatnonzero(count)
    grid = np.arange(n)
    x = np.stack([np.interp(grid, have, sums[have, i] / count[have]) for i in range(a.shape[1])], axis=1)
    # bỏ phần biến đổi chậm (nhịp thở, trôi) bằng trung bình trượt 1,25 s
    w = int(1.25 * fs) | 1
    padded = np.pad(x, ((w // 2, w // 2), (0, 0)), mode="reflect")
    cs = np.vstack([np.zeros(x.shape[1]), np.cumsum(padded, axis=0)])
    x = x - (cs[w:] - cs[:-w]) / w
    nfft = 4096
    spec = np.abs(np.fft.rfft(x * np.hanning(n)[:, None], nfft, axis=0)) ** 2
    f = np.fft.rfftfreq(nfft, 1 / fs)
    idx = np.flatnonzero((f >= HEART_BAND[0]) & (f <= HEART_BAND[1]))
    freqs, s = f[idx], spec[idx]
    total = s.sum(axis=0) + 1e-18
    top = s.argmax(axis=0)
    peakiness = np.array([s[np.abs(freqs - freqs[k]) <= 0.08, i].sum() for i, k in enumerate(top)]) / total
    best = np.argsort(peakiness)[-15:]
    combined = (s[:, best] / total[best]).sum(axis=1)
    weighted = combined.copy()
    if breath_hz:  # hạ trọng số hài của nhịp thở
        for h in range(2, 8):
            weighted[np.abs(freqs - h * breath_hz) <= 0.04] *= 0.4
    k = int(weighted.argmax())
    peak = freqs[k]
    if 0 < k < len(freqs) - 1:  # nội suy parabol quanh đỉnh
        l, c, r = combined[k - 1:k + 2]
        if l - 2 * c + r < 0:
            peak += 0.5 * (l - r) / (l - 2 * c + r) * (freqs[1] - freqs[0])
    confidence = float(combined[np.abs(freqs - freqs[k]) <= 0.08].sum() / combined.sum())
    if peak < HEART_BAND[0] + 0.05 or peak > HEART_BAND[1] - 0.05:
        confidence *= 0.5  # đỉnh sát mép dải thường là rò từ ngoài vào
    return dict(bpm=float(peak * 60), confidence=confidence, freqs=freqs, spectrum=combined / combined.max())


# Hai dải để vẽ sóng: tốc độ lấy mẫu, sườn dưới, sườn trên của bộ lọc (Hz), đoạn đệm (s)
BANDS = {"tim": dict(fs=25.0, low=(0.6, 0.85), high=(2.0, 2.4), pad=4),
         "tho": dict(fs=10.0, low=(0.05, 0.1), high=(0.5, 0.65), pad=10)}


def _band_signal(t, a, kind):
    """Đưa về lưới đều rồi lọc dải (không lệch pha). Trả (thời gian, tín hiệu [mẫu, sóng mang])."""
    cfg = BANDS[kind]
    fs = cfg["fs"]
    n = int((t[-1] - t[0]) * fs) + 1
    idx = np.minimum(((t - t[0]) * fs).astype(int), n - 1)
    sums = np.zeros((n, a.shape[1]))
    np.add.at(sums, idx, a)
    count = np.bincount(idx, minlength=n)
    have = np.flatnonzero(count)
    grid = np.arange(n)
    x = np.stack([np.interp(grid, have, sums[have, i] / count[have]) for i in range(a.shape[1])], axis=1)
    pad = min(int(cfg["pad"] * fs), n - 1)
    x = np.pad(x - x.mean(axis=0), ((pad, pad), (0, 0)), mode="reflect")
    f = np.fft.rfftfreq(len(x), 1 / fs)
    ramp = lambda lo, hi: 0.5 - 0.5 * np.cos(np.pi * np.clip((f - lo) / (hi - lo), 0, 1))
    gain = ramp(*cfg["low"]) * (1 - ramp(*cfg["high"]))
    x = np.fft.irfft(np.fft.rfft(x, axis=0) * gain[:, None], len(x), axis=0)[pad:pad + n]
    return t[0] + grid / fs, x


def wave_projection(t, a, kind, previous=None):
    """Chọn cách trộn các sóng mang con thành một đường sóng (thành phần chính của các sóng rõ nhất)."""
    _, x = _band_signal(t, a, kind)
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))[:, None], 2048, axis=0)) ** 2
    best = np.argsort(spec.max(axis=0) / (spec.sum(axis=0) + 1e-18))[-15:]
    _, s, vt = np.linalg.svd(x[:, best], full_matrices=False)
    weights = np.zeros(a.shape[1])
    weights[best] = vt[0]
    if previous is not None and len(previous["weights"]) == len(weights):
        if np.dot(x @ weights, x @ previous["weights"]) < 0:  # giữ chiều sóng ổn định
            weights = -weights
    scale = float(s[0] / np.sqrt(len(x))) + 1e-12
    return dict(kind=kind, weights=weights, scale=scale)


def wave(t, a, projection, seconds, trim):
    """Đường sóng THẬT từ CSI trong một dải. Dải tim KHÔNG phải điện tâm đồ.

    Trả (giây tính lùi từ hiện tại, biên độ đã phóng cho vừa khung). Bỏ `trim` giây mới nhất vì mép lọc méo.
    Vì được phóng cho vừa khung nên nhiễu thuần cũng cao như tín hiệu, và vì lọc dải nên cũng uốn lượn.
    """
    grid, x = _band_signal(t, a, projection["kind"])
    rel = grid - t[-1]
    keep = (rel <= -trim) & (rel >= -seconds - trim)
    return rel[keep] + trim, (x[keep] @ projection["weights"]) / projection["scale"]


def motion_level(score, baseline, thr_on):
    """0 = như nền yên, 50 = đúng ngưỡng báo chuyển động, 100 = dao động rất mạnh."""
    if not np.isfinite(score) or thr_on <= baseline:
        return float("nan")
    return float(np.clip((score - baseline) / (thr_on - baseline) * 50, 0, 100))


BREATH_WINDOW = 30.0
BREATH_BAND = (0.1, 0.5)  # Hz, tức 6-30 lần/phút
BREATH_MIN_CONFIDENCE = 0.55


def breathing_estimate(t, a, fs=10.0, weak=False):
    """THỬ NGHIỆM. Trả (nhịp/phút hoặc None, độ tin 0..1).

    weak=True: luôn trả đỉnh mạnh nhất (không sát mép dải) dù tín hiệu yếu, người gọi phải ghi rõ là yếu.

    Chỉ có nghĩa khi đúng một người ngồi/nằm yên. Chưa kiểm chứng bằng đếm tay.
    Độ tin = tỉ phần công suất 0,07-1 Hz nằm gọn quanh đỉnh, trên các sóng mang con rõ nhất.
    """
    if t[-1] - t[0] < BREATH_WINDOW * 0.95:
        return None, 0.0
    grid = np.arange(t[0], t[-1], 1 / fs)
    x = np.stack([np.interp(grid, t, a[:, i]) for i in range(a.shape[1])], axis=1)
    # làm trơn rồi bỏ xu hướng tuyến tính
    n = np.arange(len(grid), dtype=float)
    n -= n.mean()
    x = x - x.mean(axis=0)
    x -= np.outer(n, n @ x / (n @ n))
    nfft = 4096
    spec = np.abs(np.fft.rfft(x * np.hanning(len(grid))[:, None], nfft, axis=0)) ** 2
    f = np.fft.rfftfreq(nfft, 1 / fs)
    wide = (f >= 0.07) & (f <= 1.0)
    band = (f >= BREATH_BAND[0]) & (f <= BREATH_BAND[1])
    total = spec[wide].sum(axis=0) + 1e-12
    ratio = spec[band].max(axis=0) / total
    best = np.argsort(ratio)[-10:]
    combined = (spec[:, best] / total[best]).sum(axis=1)
    inner = (f >= BREATH_BAND[0] + 0.015) & (f <= BREATH_BAND[1] - 0.015)
    idx = np.flatnonzero(inner if weak else band)
    k = idx[np.argmax(combined[idx])]
    near = wide & (np.abs(f - f[k]) <= 0.04)
    confidence = float(combined[near].sum() / combined[wide].sum())
    at_edge = f[k] < BREATH_BAND[0] + 0.015 or f[k] > BREATH_BAND[1] - 0.015
    if not weak and (at_edge or confidence < BREATH_MIN_CONFIDENCE):
        return None, confidence
    return float(f[k] * 60), confidence
