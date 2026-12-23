"""用首批人工核对的结果生成本机模型和初始记录。输入输出都含个人数据，只放本机。

用法：python make_model.py <核对目录> <settings.json> <输出目录>
"""
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression

CAMPUS = 0.35


def main(source: Path, settings: Path, output: Path) -> None:
    rows = json.loads((source / "p3.json").read_text())
    x = np.fromfile(source / "fp.bin", np.float32).reshape(len(rows), -1)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    album = set((source / "got.txt").read_text().split())
    use = np.array([r["t"] >= "2021-09" for r in rows])
    y = np.array([r["id"] in album for r in rows])
    campus = np.array([r["campus"] for r in rows], dtype=float)
    model = LogisticRegression(C=10, max_iter=1000, class_weight="balanced")
    model.fit(np.c_[x, CAMPUS * campus][use], y[use])
    w = model.coef_[0]
    output.mkdir(parents=True, exist_ok=True)
    (output / "model.json").write_text(json.dumps({
        "weights": [float(v) for v in w[:-1]],
        "campusWeight": float(w[-1] * CAMPUS),
        "bias": float(model.intercept_[0]),
        "settings": json.loads(settings.read_text()),
    }))
    full = lambda ids: sorted(f"{i}/L0/001" for i in ids)
    seen = {r["id"] for r in json.loads((source / "index.json").read_text())} | album
    (output / "state.json").write_text(json.dumps(
        {"seen": full(seen), "album": full(album), "examples": [], "unsure": []}))
    print(f"训练 {use.sum()}，工作 {y[use].sum()}，已看过 {len(seen)}")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]))
