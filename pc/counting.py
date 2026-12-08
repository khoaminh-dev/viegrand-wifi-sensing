"""Đếm người THÔ từ CSI của một cặp ESP. Không có cách tính "đúng" sẵn: phải HỌC MẪU trong chính căn phòng
và chính vị trí hai bo (0, 1, 2, 3 người cử động), rồi phân loại cửa sổ 5 s gần nhất theo mẫu gần nhất.

Chỉ là thống kê trên một con số tổng hợp của mọi người trong vùng giữa hai bo, không tách được từng người.
"""
import json
from pathlib import Path

import numpy as np

import csi_core as core

WINDOW = 5.0
FEATURE_NAMES = ["log10 dao động", "độ giật (cv)", "phần thành phần 1", "phần 3 thành phần"]
MIN_ROWS = 20


def features(a):
    """Vector đặc trưng của một cửa sổ biên độ [gói, sóng mang con], hoặc None nếu quá ngắn."""
    n = len(a)
    if n < 100 or a.shape[1] < 8:
        return None
    w = max(8, n // 5)  # cửa sổ con ~1 s
    step = max(1, n // 20)
    scores = np.array([core.motion_score(a[i:i + w]) for i in range(0, n - w + 1, step)])
    m = float(scores.mean())
    cv = float(scores.std() / (m + 1e-9))
    x = a[::2] - a[::2].mean(axis=0)
    lam = np.linalg.svd(x, compute_uv=False) ** 2
    total = float(lam.sum()) + 1e-18
    return np.array([np.log10(m + 1e-6), cv, lam[0] / total, lam[:3].sum() / total])


class CountModel:
    """Tâm từng mức người trong không gian đặc trưng đã chuẩn hóa; đoán theo tâm gần nhất."""

    def __init__(self):
        self.rows = {}  # số người -> mảng [mẫu, đặc trưng]
        self.centroids, self.scale = {}, None

    @property
    def classes(self):
        return sorted(self.rows)

    @property
    def ready(self):
        return len(self.centroids) >= 2

    def set_rows(self, k, rows):
        self.rows[int(k)] = np.asarray(rows, dtype=float)
        self.fit()

    def clear(self):
        self.rows, self.centroids, self.scale = {}, {}, None

    def fit(self):
        self.centroids, self.scale = {}, None
        if len(self.rows) < 2:
            return
        self.centroids = {k: r.mean(axis=0) for k, r in self.rows.items()}
        within = np.sqrt(np.mean([r.var(axis=0) for r in self.rows.values()], axis=0))
        spread = np.ptp(np.stack(list(self.centroids.values())), axis=0)
        self.scale = np.maximum(within, np.maximum(0.1 * spread, 1e-3))

    def predict(self, f):
        """(số người, độ rõ 0..1). Độ rõ nhỏ = nằm giữa hai mức."""
        d = {k: float((((f - c) / self.scale) ** 2).sum()) for k, c in self.centroids.items()}
        order = sorted(d, key=d.get)
        best = order[0]
        margin = (d[order[1]] - d[best]) / (d[order[1]] + d[best] + 1e-9)
        return best, float(margin)

    def holdout(self):
        """Học trên nửa đầu mỗi mức, thử trên nửa sau. Trả tỉ lệ đúng hoặc None nếu chưa đủ mẫu."""
        part = CountModel()
        tests = {}
        for k, r in self.rows.items():
            if len(r) >= 8:
                h = len(r) // 2
                part.rows[k], tests[k] = r[:h], r[h:]
        part.fit()
        if not part.ready:
            return None
        hits = total = 0
        for k, r in tests.items():
            for f in r:
                hits += part.predict(f)[0] == k
                total += 1
        return hits / total

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": 1, "features": FEATURE_NAMES,
                                    "classes": {str(k): r.tolist() for k, r in self.rows.items()}}),
                        encoding="utf-8")

    def load(self, path):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            self.rows = {int(k): np.asarray(v, dtype=float) for k, v in data["classes"].items()
                         if len(v) >= MIN_ROWS and np.asarray(v).shape[1] == len(FEATURE_NAMES)}
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            self.rows = {}
        self.fit()
        return bool(self.rows)
