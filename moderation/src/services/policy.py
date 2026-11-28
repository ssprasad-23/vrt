"""Moderation policy: THE place that decides which labels matter and at what score.

To flag a new label, add one line to TARGET_LABELS (it must be a label the model
outputs - see detector.NUDENET_LABELS). Bump POLICY_VERSION when you change rules.

Verdict is binary: a video FAILS if any flagged label scores at or above its threshold,
otherwise it PASSES.

Thresholds can be overridden without code changes via env vars:
    THRESHOLD_FEMALE_BREAST_EXPOSED=0.5
"""
from __future__ import annotations

import os

POLICY_VERSION = "v3"

# label -> fail threshold (score >= threshold means FAIL)
TARGET_LABELS: dict[str, float] = {
    "FEMALE_GENITALIA_EXPOSED": 0.50,
    "MALE_GENITALIA_EXPOSED":   0.40,
    "ANUS_EXPOSED":             0.20,
    "FEMALE_BREAST_EXPOSED":    0.70,  # NudeNet has no nipple-only class
}

PASS, FAIL = "pass", "fail"


def _apply_env_overrides() -> None:
    for label in list(TARGET_LABELS):
        raw = os.getenv(f"THRESHOLD_{label}")
        if not raw:
            continue
        threshold = float(raw)
        if not 0 <= threshold <= 1:
            raise ValueError(f"THRESHOLD_{label} must be between 0 and 1, got {raw!r}")
        TARGET_LABELS[label] = threshold


_apply_env_overrides()


def validate_labels(model_labels: set[str]) -> None:
    """Fail fast if TARGET_LABELS contains a label the model can never output (typos)."""
    unknown = set(TARGET_LABELS) - set(model_labels)
    if unknown:
        raise ValueError(f"TARGET_LABELS contains labels the model does not output: {sorted(unknown)}")


def filter_detections(detections: list[dict]) -> list[dict]:
    """Keep only detections for labels we moderate on."""
    return [d for d in detections if d["class"] in TARGET_LABELS]


def detection_verdict(det: dict) -> str:
    return FAIL if det["score"] >= TARGET_LABELS[det["class"]] else PASS


class VideoAggregate:
    """Accumulates per-frame detections into one verdict for the whole video."""

    def __init__(self) -> None:
        self.verdict = PASS
        self.max_score = 0.0
        self.detections: list[dict] = []
        self.frames_processed = 0

    def add_frame(self, frame_key: str, detections: list[dict], timestamp_s: float | None) -> None:
        self.frames_processed += 1
        for det in filter_detections(detections):
            v = detection_verdict(det)
            if v == FAIL:
                self.verdict = FAIL
            self.max_score = max(self.max_score, float(det["score"]))
            if v == FAIL:  # only report detections that matter
                self.detections.append({
                    "label": det["class"],
                    "score": round(float(det["score"]), 4),
                    "frame_key": frame_key,
                    "timestamp_s": timestamp_s,
                    "box": [int(x) for x in det["box"]],
                })

    @property
    def is_fail(self) -> bool:
        return self.verdict == FAIL

    def result(self, job_id: str, stopped_early: bool) -> dict:
        return {
            "job_id": job_id,
            "verdict": self.verdict,
            "max_score": round(self.max_score, 4),
            "policy_version": POLICY_VERSION,
            "frames_processed": self.frames_processed,
            "stopped_early": stopped_early,
            "detections": sorted(self.detections, key=lambda d: -d["score"]),
        }
