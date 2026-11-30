import pytest

from src.services import policy
from src.utility.detector import NUDENET_LABELS
from src.services.policy import FAIL, PASS, VideoAggregate


def det(label, score, box=(0, 0, 10, 10)):
    return {"class": label, "score": score, "box": list(box)}


def test_filters_non_target_labels():
    dets = [det("FACE_FEMALE", 0.99), det("BELLY_EXPOSED", 0.9), det("ANUS_EXPOSED", 0.5)]
    assert [d["class"] for d in policy.filter_detections(dets)] == ["ANUS_EXPOSED"]


@pytest.mark.parametrize("score,expected", [(0.1, PASS), (0.39, PASS), (0.40, FAIL), (0.99, FAIL)])
def test_thresholds(score, expected):
    assert policy.detection_verdict(det("MALE_GENITALIA_EXPOSED", score)) == expected


def test_aggregate_takes_worst_across_frames():
    agg = VideoAggregate()
    agg.add_frame("v/1.jpg", [det("FACE_MALE", 0.99)], 0.0)
    agg.add_frame("v/2.jpg", [det("FEMALE_BREAST_EXPOSED", 0.7)], 1.0)
    assert agg.verdict == FAIL
    agg.add_frame("v/3.jpg", [det("FEMALE_GENITALIA_EXPOSED", 0.9)], 2.0)
    r = agg.result("v", stopped_early=False)
    assert r["verdict"] == FAIL
    assert r["max_score"] == 0.9
    assert r["frames_processed"] == 3
    assert [d["frame_key"] for d in r["detections"]] == ["v/3.jpg", "v/2.jpg"]  # sorted by score
    assert r["detections"][0]["timestamp_s"] == 2.0


def test_clean_video_passes():
    agg = VideoAggregate()
    agg.add_frame("v/1.jpg", [], 0.0)
    agg.add_frame("v/2.jpg", [det("FEMALE_BREAST_COVERED", 0.95)], 1.0)
    r = agg.result("v", False)
    assert r["verdict"] == PASS and r["detections"] == []


def test_target_labels_exist_in_model():
    policy.validate_labels(NUDENET_LABELS)  # should not raise


def test_typo_label_fails_fast(monkeypatch):
    monkeypatch.setitem(policy.TARGET_LABELS, "BUTTOCK_EXPOSED", 0.5)
    with pytest.raises(ValueError, match="BUTTOCK_EXPOSED"):
        policy.validate_labels(NUDENET_LABELS)


def test_env_override(monkeypatch):
    monkeypatch.setenv("THRESHOLD_ANUS_EXPOSED", "0.3")
    monkeypatch.setitem(policy.TARGET_LABELS, "ANUS_EXPOSED", 0.5)
    policy._apply_env_overrides()
    assert policy.TARGET_LABELS["ANUS_EXPOSED"] == 0.3


def test_bad_env_override(monkeypatch):
    monkeypatch.setenv("THRESHOLD_ANUS_EXPOSED", "1.5")
    with pytest.raises(ValueError):
        policy._apply_env_overrides()
