"""Synthetic evidence-binding regressions; these fixtures are not real evidence."""
import copy
import hashlib
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("hey_tars_readiness", ROOT / "training/hey_tars/assess_production_readiness.py")
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)
MODEL = "d" * 64


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def positive(index, split):
    return {"label": "positive", "split": split, "recording_type": "human_recording",
            "acquisition_method": "consented_human_recording", "speaker_id": f"{split}-speaker-{index % 10}",
            "source_id": f"{split}-positive-{index}", "sha256": digest(f"p-{split}-{index}"),
            "license": "fixture-consent"}


def negative(index, split):
    return {"label": "negative", "split": split, "source_id": f"{split}-negative-{index}",
            "sha256": digest(f"n-{split}-{index}"), "license": "fixture-license", "duration_seconds": 1080.}


def fixtures():
    positives = {"entries": [positive(i, s) for s in ("validation", "test") for i in range(100)]}
    negatives = [{"entries": [negative(i, s) for s in ("validation", "test") for i in range(10)]}]

    def report(split):
        pos = [e for e in positives["entries"] if e["split"] == split]
        neg = [e for e in negatives[0]["entries"] if e["split"] == split]
        return {"split": split, "started_at_utc": "2026-01-01T00:00:00Z" if split == "validation" else "2026-01-03T00:00:00Z",
                "completed_at_utc": "2026-01-01T01:00:00Z" if split == "validation" else "2026-01-03T01:00:00Z", "positive_entries": len(pos), "thresholds": {"0.5": {
                    "negative_duration_seconds": 10800., "positive_detected": 98, "negative_events": 1}},
                "evidence": {"schema": "tars_real_human_evaluation_v1", "model_sha256": MODEL,
                    "positive_manifest_fingerprint": MODULE.fingerprint(positives),
                    "negative_manifest_fingerprints": [MODULE.fingerprint(negatives[0])],
                    "positive_audio_sha256": sorted(e["sha256"] for e in pos),
                    "negative_audio_sha256": sorted(e["sha256"] for e in neg),
                    "positive_source_ids": sorted({e["source_id"] for e in pos}),
                    "negative_source_ids": sorted({e["source_id"] for e in neg}),
                    "positive_speaker_ids": sorted({e["speaker_id"] for e in pos}),
                    "audio_hashes_verified": True, "complete_pcm_verified": True}}
    mic = {"status": "pass", "model_sha256": MODEL, "recorded_at": "2026-01-03T00:00:00Z", "device": "fixture",
           "evidence_type": "physical_microphone", "threshold": "0.5"}
    return positives, negatives, report("validation"), report("test"), mic


class TestHeyTarsProductionReadiness(unittest.TestCase):
    def assess(self, data):
        pos, neg, calibration, test, mic = data
        frozen = {"schema": "tars_frozen_wake_threshold_v1", "model_sha256": MODEL,
                  "validation_report_fingerprint": MODULE.fingerprint(calibration), "threshold": "0.5",
                  "frozen_at_utc": "2026-01-02T00:00:00Z", "runtime_enable_allowed": False}
        if isinstance(test.get("evidence"), dict):
            test["evidence"]["frozen_config_fingerprint"] = MODULE.fingerprint(frozen)
        return MODULE.assess(pos, neg, test, mic, calibration=calibration, frozen_config=frozen, model_sha256=MODEL)

    def test_consistent_fixture_meets_existing_gates(self):
        result = self.assess(fixtures())
        self.assertEqual(result["decision"], "PASS")
        self.assertEqual(result["accepted_threshold"], "0.5")

    def test_unbound_legacy_or_synthetic_report_fails(self):
        data = list(fixtures())
        del data[3]["evidence"]
        self.assertEqual(self.assess(data)["decision"], "FAIL")
        self.assertFalse(MODULE.is_real_human_positive({"recording_type": "synthetic", "acquisition_method": "human_recording"}))

    def test_one_second_manifest_cannot_pass_as_three_hours(self):
        pos = {"entries": [{"label": "positive", "split": "test", "recording_type": "human_recording",
                            "source_id": f"fixture-{i}", "speaker_id": f"fixture-{i}"} for i in range(100)]}
        neg = {"entries": [{"label": "negative", "split": "test", "source_id": "one-second", "duration_seconds": 1}]}
        report = {"split": "test", "thresholds": {"0.5": {"negative_duration_seconds": 10800,
                  "recall": 1., "precision_event_level": 1., "f1_event_level": 1., "negative_events_per_hour": 0.}}}
        result = MODULE.assess(pos, [neg], report, {"status": "pass"})
        self.assertEqual(result["decision"], "FAIL")
        self.assertFalse(result["runtime_integration_permitted"])

    def test_manifest_duration_cannot_be_inflated_by_report(self):
        data = list(fixtures())
        data[1][0]["entries"][-1]["duration_seconds"] = 1.
        result = self.assess(data)
        self.assertEqual(result["decision"], "FAIL")
        self.assertIn("duration", " ".join(result["failures"]))

    def test_missing_speaker_id_or_duplicate_audio_cannot_pass(self):
        for mode in ("speaker", "duplicate"):
            data = list(fixtures())
            test_rows = [e for e in data[0]["entries"] if e["split"] == "test"]
            if mode == "speaker":
                test_rows[0].pop("speaker_id")
            else:
                test_rows[1]["sha256"] = test_rows[0]["sha256"]
            self.assertEqual(self.assess(data)["decision"], "FAIL")
        data = list(fixtures())
        validation_row = next(e for e in data[0]["entries"] if e["split"] == "validation")
        validation_row.pop("speaker_id")
        self.assertIn("all human positive splits", " ".join(self.assess(data)["failures"]))

    def test_calibration_is_required_and_cannot_overlap_test(self):
        data = list(fixtures())
        data[2] = {}
        self.assertEqual(self.assess(data)["decision"], "FAIL")
        data = list(fixtures())
        data[2]["evidence"]["positive_audio_sha256"][0] = data[3]["evidence"]["positive_audio_sha256"][0]
        self.assertIn("overlaps", " ".join(self.assess(data)["failures"]))
        data = list(fixtures())
        data[2]["evidence"]["positive_audio_sha256"][0] = data[3]["evidence"]["negative_audio_sha256"][0]
        self.assertIn("cross-label overlap", " ".join(self.assess(data)["failures"]))

    def test_missing_model_or_mic_identity_fails(self):
        data = list(fixtures())
        data[4] = {"status": "pass"}
        result = self.assess(data)
        self.assertIn("microphone", " ".join(result["failures"]))
        self.assertIsNone(result["accepted_threshold"])
        data = list(fixtures())
        data[3]["evidence"]["model_sha256"] = "a" * 64
        self.assertIn("model hash", " ".join(self.assess(data)["failures"]))
        data = list(fixtures())
        data[4]["evidence_type"] = "synthetic_fixture"
        self.assertIn("microphone", " ".join(self.assess(data)["failures"]))

    def test_threshold_must_be_frozen_before_test_scoring(self):
        data = list(fixtures())
        data[3]["started_at_utc"] = "2026-01-01T02:00:00Z"
        self.assertIn("earlier frozen", " ".join(self.assess(data)["failures"]))

    def test_training_validation_speaker_leakage_fails_closed(self):
        data = list(fixtures())
        validation_row = next(e for e in data[0]["entries"] if e["split"] == "validation")
        training_row = positive(300, "train")
        training_row["speaker_id"] = validation_row["speaker_id"]
        data[0]["entries"].append(training_row)
        self.assertIn("train/validation leakage by speaker_id", " ".join(self.assess(data)["failures"]))

    def test_threshold_and_nonfinite_metrics_fail_closed(self):
        for value in (float("inf"), float("nan"), -1):
            data = list(fixtures())
            data[3]["thresholds"]["0.5"]["negative_duration_seconds"] = value
            self.assertEqual(self.assess(data)["decision"], "FAIL")
        data = list(fixtures())
        data[3]["thresholds"]["0.6"] = copy.deepcopy(data[3]["thresholds"]["0.5"])
        self.assertIn("exactly one", " ".join(self.assess(data)["failures"]))

    def test_programmatic_overrides_cannot_weaken_the_production_gate(self):
        pos, neg, calibration, test, mic = fixtures()
        for override in ({"min_real_positive_test_clips": 1}, {"min_recall": .1},
                         {"max_false_activations_per_hour": 999}, {"min_recall": float("nan")}):
            with self.assertRaisesRegex(ValueError, "cannot weaken"):
                MODULE.assess(pos, neg, test, mic, override, calibration=calibration, model_sha256=MODEL)


if __name__ == "__main__":
    unittest.main()
