"""Synthetic fixtures exercising evaluator, frozen threshold, and gate binding."""
import json
import sys
import tempfile
import unittest
import wave
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training" / "hey_tars"))
import assess_production_readiness as gate
import evaluate_experimental_model as evaluator
import freeze_wake_threshold as freeze


class FakeModel:
    def __init__(self, **_):
        self.models = {"fixture": object()}

    def predict_clip(self, audio, **_):
        score = .9 if np.mean(audio) > 0 else 0.
        return [{"fixture": score}] * (int(np.ceil(len(audio) / 1280)) + 26)


class EvidenceBindingTests(unittest.TestCase):
    def test_human_selection_excludes_synthetic_even_when_manifest_is_mixed(self):
        manifest = {"entries": [
            {"label": "positive", "split": "test", "path": "real.wav", "recording_type": "human_recording"},
            {"label": "positive", "split": "test", "path": "positive_piper_fake.wav", "recording_type": "synthetic"},
        ]}
        self.assertEqual([e["path"] for e in evaluator.select_positive_entries(manifest, "test", "human")], ["real.wav"])

    def test_source_boundaries_count_separate_negative_events(self):
        result = evaluator.compute_threshold_metrics([.9], [.9, .9], 1., [.5],
                                                     negative_streams=[[.9], [.9]])
        self.assertEqual(result["0.5"]["negative_events"], 2)
        self.assertEqual(result["0.5"]["negative_duration_seconds"], 1.)

    def test_missing_or_invalid_model_scores_do_not_become_negatives(self):
        for predictions in ([], [{}], [{"model": float("nan")}], [{"model": 1.1}]):
            with self.assertRaises(ValueError):
                evaluator.checked_scores(predictions, "model")

    def test_missing_or_unaccounted_negative_frames_cannot_pass_as_zero_events(self):
        with self.assertRaisesRegex(ValueError, "finite scores"):
            evaluator.compute_threshold_metrics([.9], [], 3600., [.5])
        with self.assertRaisesRegex(ValueError, "account for every"):
            evaluator.compute_threshold_metrics([.9], [.8, .8], 3600., [.5], negative_streams=[[.8]])
        with self.assertRaisesRegex(ValueError, "finite scores"):
            evaluator.compute_threshold_metrics([.9], [float("nan")], 3600., [.5])

    def test_preflight_rejects_same_source_with_opposite_labels(self):
        positive = {"entries": [{"label": "positive", "split": "validation", "source_id": "same",
                                  "sha256": "a" * 64, "speaker_id": "fixture", "license": "fixture",
                                  "recording_type": "human_recording"}]}
        negative = {"entries": [{"label": "negative", "split": "validation", "source_id": "same",
                                  "sha256": "b" * 64, "license": "fixture"}]}
        with self.assertRaisesRegex(ValueError, "source overlap"):
            evaluator.preflight_human_partitions(positive, [negative])

    def test_human_audio_hash_and_completeness_are_required(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "sample.wav"
            with wave.open(str(path), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(16000)
                output.writeframes(np.ones(8000, dtype="<i2").tobytes())
            entry = {"path": path.name, "sha256": gate.file_sha256(path), "duration_seconds": .5,
                     "source_id": "fixture", "speaker_id": "fixture", "license": "fixture"}
            self.assertTrue(evaluator.verify_evaluated_audio(entry, root, require_speaker=True).samefile(path))
            with self.assertRaisesRegex(ValueError, "escapes"):
                evaluator.verify_evaluated_audio({**entry, "path": "../outside.wav"}, root)
            path.write_bytes(path.read_bytes()[:-1])
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                evaluator.verify_evaluated_audio(entry, root)
            with self.assertRaisesRegex(ValueError, "truncated"):
                evaluator.read_wav(path)

    def test_fake_end_to_end_requires_frozen_model_bound_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            model = root / "fixture.onnx"
            model.write_bytes(b"fixture model, not an actual model")
            positives, negatives = [], []
            for index, split in enumerate(("validation", "test")):
                for label in ("positive", "negative"):
                    path = root / f"{split}-{label}.wav"
                    with wave.open(str(path), "wb") as output:
                        output.setnchannels(1)
                        output.setsampwidth(2)
                        output.setframerate(16000)
                        output.writeframes(np.full(8000, (1000 + index) if label == "positive" else -(1000 + index), dtype="<i2").tobytes())
                    entry = {"path": path.name, "sha256": gate.file_sha256(path), "duration_seconds": .5,
                             "label": label, "split": split, "source_id": f"{split}-{label}", "license": "fixture"}
                    if label == "positive":
                        entry.update(recording_type="human_recording", acquisition_method="consented_human_recording",
                                     speaker_id=f"{split}-speaker")
                    (positives if label == "positive" else negatives).append(entry)
            positive_manifest = {"root_dir": ".", "entries": positives}
            negative_manifest = {"root_dir": ".", "entries": negatives}
            pos_path, neg_path = root / "positive.json", root / "negative.json"
            pos_path.write_text(json.dumps(positive_manifest), encoding="utf-8")
            neg_path.write_text(json.dumps(negative_manifest), encoding="utf-8")
            base_args = ["eval", "--model", str(model), "--positive-manifest", str(pos_path),
                         "--negative-manifest", str(neg_path), "--positive-kind", "human", "--thresholds", "0.5"]
            validation_path = root / "validation.json"
            with patch.object(evaluator, "Model", FakeModel), patch.object(sys, "argv", base_args + ["--split", "validation",
                    "--output-json", str(validation_path), "--output-markdown", str(root / "validation.md")]):
                evaluator.main()
            validation = json.loads(validation_path.read_text(encoding="utf-8"))
            model_hash = gate.file_sha256(model)
            frozen_path = root / "frozen.json"
            with patch.object(sys, "argv", ["freeze", "--validation-report", str(validation_path),
                    "--model", str(model), "--threshold", "0.5", "--output", str(frozen_path)]):
                freeze.main()
            frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
            original_frozen = frozen_path.read_bytes()
            with patch.object(sys, "argv", ["freeze", "--validation-report", str(validation_path),
                    "--model", str(model), "--threshold", "0.5", "--output", str(frozen_path)]):
                with self.assertRaises(SystemExit):
                    freeze.main()
            self.assertEqual(frozen_path.read_bytes(), original_frozen)
            freeze.validate_frozen(frozen, validation, model_hash, "0.5")
            test_path = root / "test.json"
            with patch.object(evaluator, "Model", FakeModel), patch.object(sys, "argv", base_args + ["--split", "test",
                    "--validation-report", str(validation_path), "--frozen-config", str(frozen_path),
                    "--output-json", str(test_path), "--output-markdown", str(root / "test.md")]):
                evaluator.main()
            test = json.loads(test_path.read_text(encoding="utf-8"))
            mic = {"status": "pass", "model_sha256": model_hash, "recorded_at": datetime.now(timezone.utc).isoformat(),
                   "device": "synthetic fixture", "evidence_type": "physical_microphone", "threshold": "0.5"}
            result = gate.assess(positive_manifest, [negative_manifest], test, mic,
                                 calibration=validation, frozen_config=frozen, model_sha256=model_hash)
            self.assertEqual(result["decision"], "FAIL")  # Synthetic fixture cannot meet real production quotas.
            self.assertNotIn("fingerprints", " ".join(result["failures"]))
            self.assertNotIn("unbound", " ".join(result["failures"]))
            altered = dict(frozen, threshold="0.9")
            with self.assertRaisesRegex(ValueError, "does not match"):
                freeze.validate_frozen(altered, validation, model_hash, "0.5")
            positives[-1]["speaker_id"] = positives[0]["speaker_id"]
            self.assertEqual(gate.assess(positive_manifest, [negative_manifest], test, mic,
                                         calibration=validation, frozen_config=frozen, model_sha256=model_hash)["decision"], "FAIL")
            pos_path.write_text(json.dumps(positive_manifest), encoding="utf-8")
            untouched_model = Mock()
            with patch.object(evaluator, "Model", untouched_model), patch.object(sys, "argv", base_args + ["--split", "test",
                    "--validation-report", str(validation_path), "--frozen-config", str(frozen_path),
                    "--output-json", str(root / "rejected.json"), "--output-markdown", str(root / "rejected.md")]):
                with self.assertRaisesRegex(ValueError, "split isolation"):
                    evaluator.main()
            untouched_model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
