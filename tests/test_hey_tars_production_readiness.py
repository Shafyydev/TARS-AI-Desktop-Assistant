"""Regression tests for the fail-closed Hey TARS deployment gate."""

import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "hey_tars_readiness", ROOT / "training" / "hey_tars" / "assess_production_readiness.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def real_positive(index: int) -> dict:
    return {
        "label": "positive", "split": "test", "recording_type": "human_recording",
        "acquisition_method": "consented_human_recording", "speaker_id": f"speaker-{index}",
        "source_id": f"recording-{index}", "license": "consent-on-file",
    }


def negative(index: int) -> dict:
    return {"label": "negative", "split": "test", "source_id": f"negative-{index}", "speaker_id": f"n-{index}"}


def passing_evaluation() -> dict:
    return {"split": "test", "thresholds": {"0.5": {
        "negative_duration_seconds": 3 * 3600, "recall": 0.97,
        "precision_event_level": 0.94, "f1_event_level": 0.955,
        "negative_events_per_hour": 0.2,
    }}}


class TestHeyTarsProductionReadiness(unittest.TestCase):
    def test_synthetic_piper_data_and_missing_microphone_evidence_fail(self):
        positive = {"entries": [{"label": "positive", "split": "test", "source_id": "piper:voice", "acquisition_method": "synthetic_augmentation"}]}
        result = MODULE.assess(positive, [{"entries": [negative(1)]}], passing_evaluation())
        self.assertEqual(result["decision"], "FAIL")
        self.assertFalse(result["runtime_integration_permitted"])
        self.assertIn("real-human positives", " ".join(result["failures"]))
        self.assertIn("microphone", " ".join(result["failures"]))

    def test_all_independent_evidence_and_threshold_gates_pass(self):
        positive = {"entries": [real_positive(i) for i in range(100)]}
        result = MODULE.assess(
            positive, [{"entries": [negative(i) for i in range(10)]}], passing_evaluation(), {"status": "pass"}
        )
        self.assertEqual(result["decision"], "PASS")
        self.assertEqual(result["accepted_threshold"], "0.5")

    def test_insufficient_negative_duration_cannot_be_masked_by_good_scores(self):
        positive = {"entries": [real_positive(i) for i in range(100)]}
        evaluation = passing_evaluation()
        evaluation["thresholds"]["0.5"]["negative_duration_seconds"] = 120
        result = MODULE.assess(
            positive, [{"entries": [negative(i) for i in range(10)]}], evaluation, {"status": "pass"}
        )
        self.assertEqual(result["decision"], "FAIL")
        self.assertIn("no threshold", " ".join(result["failures"]))


if __name__ == "__main__":
    unittest.main()
