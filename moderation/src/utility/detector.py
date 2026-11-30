"""NudeNet wrapper. Loads the model once and returns ALL raw detections.

It does not decide what is allowed - that's policy.py's job.
"""
from __future__ import annotations

import logging

import cv2
import numpy as np

log = logging.getLogger(__name__)

# Every label NudeNet v3 can output.
NUDENET_LABELS = {
    "FEMALE_GENITALIA_COVERED", "FEMALE_GENITALIA_EXPOSED",
    "MALE_GENITALIA_EXPOSED",
    "FEMALE_BREAST_COVERED", "FEMALE_BREAST_EXPOSED",
    "MALE_BREAST_EXPOSED",
    "BUTTOCKS_COVERED", "BUTTOCKS_EXPOSED",
    "ANUS_COVERED", "ANUS_EXPOSED",
    "BELLY_COVERED", "BELLY_EXPOSED",
    "FEET_COVERED", "FEET_EXPOSED",
    "ARMPITS_COVERED", "ARMPITS_EXPOSED",
    "FACE_FEMALE", "FACE_MALE",
}


def decode_image(data: bytes) -> np.ndarray | None:
    """JPEG/PNG bytes -> BGR ndarray (None if the bytes aren't a valid image)."""
    arr = np.frombuffer(data, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


class Detector:
    labels = NUDENET_LABELS

    def __init__(self, model_path: str | None, resolution: int) -> None:
        from nudenet import NudeDetector  # imported here so tests can stub Detector

        if model_path:
            log.info("Loading NudeNet model %s (resolution %d)", model_path, resolution)
            self._model = NudeDetector(model_path=model_path, inference_resolution=resolution)
        else:
            log.info("Loading bundled NudeNet 320n model")
            self._model = NudeDetector()

    def detect_batch(self, images: list[bytes]) -> list[list[dict] | None]:
        """Returns one list of {class, score, box:[x,y,w,h]} per input image.

        Undecodable images return None: they weren't checked, which isn't the same as clean.
        """
        decoded = [decode_image(b) for b in images]
        valid_idx = [i for i, img in enumerate(decoded) if img is not None]
        results: list[list[dict] | None] = [None for _ in images]
        if not valid_idx:
            return results
        batch = [decoded[i] for i in valid_idx]
        preds = self._model.detect_batch(batch, batch_size=len(batch))
        for i, p in zip(valid_idx, preds):
            results[i] = p
        return results
