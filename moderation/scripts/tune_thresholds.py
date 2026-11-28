"""Measure how a model scores YOUR content and suggest thresholds.

Folder layout (hand-labeled frames):
    data/
      explicit/   frames that SHOULD be flagged
      safe/       frames that should NOT be flagged

Usage:
    python -m scripts.tune_thresholds data/
    python -m scripts.tune_thresholds data/ --model models/320n.onnx --resolution 320
    python -m scripts.tune_thresholds data/ --compare models/320n.onnx:320 models/640m.onnx:640

For each target label it shows two candidate fail thresholds:
  recall_t = highest score that still catches >= --min-recall of EXPLICIT frames
  fp_t     = lowest score where <= --max-fp of SAFE frames would be failed
If recall_t <= fp_t, any value in between meets both goals. If recall_t > fp_t the two goals conflict
(the model can't separate your content at that quality) - pick which mistake you'd rather make.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np

from src.utility.detector import Detector
from src.services.policy import TARGET_LABELS

EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def load(folder: Path) -> list[bytes]:
    return [p.read_bytes() for p in sorted(folder.rglob("*")) if p.suffix.lower() in EXTS]


def max_scores(detector: Detector, images: list[bytes], batch: int = 16) -> tuple[dict[str, np.ndarray], float]:
    """Per image: the highest score for each target label (0 if not detected)."""
    per_label = {label: [] for label in TARGET_LABELS}
    t0 = time.perf_counter()
    for i in range(0, len(images), batch):
        for dets in detector.detect_batch(images[i:i + batch]):
            dets = dets or []  # undecodable image
            for label in TARGET_LABELS:
                per_label[label].append(max((d["score"] for d in dets if d["class"] == label), default=0.0))
    ms_per_frame = (time.perf_counter() - t0) * 1000 / max(len(images), 1)
    return {k: np.array(v) for k, v in per_label.items()}, ms_per_frame


def any_label(scores: dict[str, np.ndarray], n: int) -> np.ndarray:
    return np.max(np.stack([scores[l] for l in TARGET_LABELS]), axis=0) if n else np.array([])


def report(name: str, detector: Detector, explicit: list[bytes], safe: list[bytes], max_fp: float, min_recall: float):
    ex, ms1 = max_scores(detector, explicit)
    sf, ms2 = max_scores(detector, safe)
    print(f"\n=== {name}  ({(ms1 + ms2) / 2:.0f} ms/frame) ===")
    print(f"{'label':28} {'explicit p50/p90':>17} {'safe p90/p99':>14} {'recall_t':>9} {'fp_t':>6}  {'current':>8}")
    for label in TARGET_LABELS:
        e, s = ex[label], sf[label]
        e_hit = e[e > 0]
        fp_t = min(float(np.quantile(s, 1 - max_fp)) + 1e-3, 1.0) if len(s) else 0.5
        recall_t = float(np.quantile(e_hit, 1 - min_recall)) if len(e_hit) else 0.5
        print(f"{label:28} {_q(e_hit, .5)}/{_q(e_hit, .9):>5} {_q(s, .9):>8}/{_q(s, .99):>5} "
              f"{recall_t:9.2f} {fp_t:6.2f}  {TARGET_LABELS[label]:8.2f}")

    # Overall, using CURRENT policy thresholds
    def failed(scores):
        return np.any(np.stack([scores[l] >= TARGET_LABELS[l] for l in TARGET_LABELS]), axis=0)

    if explicit:
        print(f"\nWith current thresholds: explicit frames failed (caught) = {failed(ex).mean():.1%}")
    if safe:
        print(f"                         safe frames failed (false positives) = {failed(sf).mean():.1%}")


def _q(a: np.ndarray, q: float) -> str:
    return f"{np.quantile(a, q):.2f}" if len(a) else "  -  "


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data", type=Path)
    ap.add_argument("--model", default="models/640m.onnx", help="'' for bundled 320n")
    ap.add_argument("--resolution", type=int, default=640)
    ap.add_argument("--compare", nargs="+", metavar="PATH:RES", help="evaluate several models")
    ap.add_argument("--max-fp", type=float, default=0.01, help="max share of safe frames failed")
    ap.add_argument("--min-recall", type=float, default=0.98, help="min share of explicit frames failed")
    args = ap.parse_args()

    explicit, safe = load(args.data / "explicit"), load(args.data / "safe")
    print(f"Loaded {len(explicit)} explicit and {len(safe)} safe frames from {args.data}")
    if not explicit and not safe:
        raise SystemExit("No images found. Expected data/explicit/ and data/safe/ folders.")

    models = [(m.rsplit(":", 1)[0], int(m.rsplit(":", 1)[1])) for m in args.compare] if args.compare \
        else [(args.model, args.resolution)]
    for path, res in models:
        report(path or "bundled-320n", Detector(path or None, res), explicit, safe, args.max_fp, args.min_recall)


if __name__ == "__main__":
    main()
