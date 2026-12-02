"""Synthetic software contracts only; no fabricated voice or accuracy evidence."""
import copy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training/hey_tars"))
from offline_phrase_scorer import OfflinePhraseScorer
from personalized_evaluation import calibrate, collect_scores, evaluate_test, fingerprint, validate_scores, write_new
from offline_personalized_verification import two_stage_decision
from core.personalized_activation import PersonalizedActivationSession


def evidence(speaker, split, key):
    return {"speaker_id": speaker, "split": split, "sha256": hashlib.sha256(key.encode()).hexdigest(),
            "source_id": speaker + "_" + split, "session_id": speaker + "_" + split}


def report(split="validation", count=1):
    training = [evidence(s, "train", s + "train") for s in ("s001", "s002", "s003")]
    rows = [{**evidence(s, split, s + split + str(i)), "phrase_score": .9,
             "speaker_score": .8 if s == "s001" else .2}
            for s in ("s001", "s002", "s003") for i in range(count)]
    return {"report_type": "personalized_clip_scores_v1", "split": split,
            "models": {"phrase": "mock-model", "speaker": "mock-model"},
            "training_evidence": training, "enrollment": training[:1], "scores": rows,
            "phrase_model_inference_performed": True, "speaker_model_inference_performed": True}


class PhraseScorerTests(unittest.TestCase):
    def scorer(self):
        scorer = OfflinePhraseScorer.__new__(OfflinePhraseScorer)
        scorer.name = "hey_tars"
        scorer.model = MagicMock()
        scorer.model.predict.return_value = {"hey_tars": .6}
        scorer.model.preprocessor._get_embeddings.return_value = np.zeros((16, 96))
        return scorer

    def test_every_clip_resets_and_includes_last_partial_chunk(self):
        scorer = self.scorer()
        with patch("offline_phrase_scorer.read_pcm16", return_value=np.ones(48001, dtype=np.float32) / 2):
            self.assertEqual(scorer("mock"), .6)
        self.assertEqual(scorer.model.reset.call_count, 2)
        self.assertEqual(scorer.model.predict.call_count, 63)
        self.assertTrue(all(call.args[0].shape == (1280,) for call in scorer.model.predict.call_args_list))
        self.assertTrue(np.all(scorer.model.preprocessor._get_embeddings.call_args.args[0] == 0))

    def test_inference_error_still_clears_buffers(self):
        scorer = self.scorer()
        scorer.model.predict.side_effect = RuntimeError("broken")
        with patch("offline_phrase_scorer.read_pcm16", return_value=np.ones(16000, dtype=np.float32)):
            with self.assertRaises(RuntimeError):
                scorer("mock")
        self.assertEqual(scorer.model.reset.call_count, 2)

    def test_invalid_or_missing_scores_cannot_be_accepted(self):
        for prediction in ({}, {"hey_tars": float("nan")}, {"hey_tars": 1.1}):
            scorer = self.scorer()
            scorer.model.predict.return_value = prediction
            with patch("offline_phrase_scorer.read_pcm16", return_value=np.ones(16000, dtype=np.float32)), self.assertRaises(ValueError):
                scorer("mock")


class PersonalEvaluationTests(unittest.TestCase):
    def test_missing_family_prevents_threshold_selection(self):
        scores = report(count=20)
        scores["scores"] = [r for r in scores["scores"] if r["speaker_id"] == "s001"]
        result = calibrate(scores)
        self.assertEqual(result["status"], "needs_validation_recordings")
        self.assertEqual(set(result["missing_coverage"]), {"s002", "s003"})
        self.assertFalse(result["threshold_selection_performed"])
        self.assertNotIn("speaker_threshold", result)

    def test_complete_validation_only_freezes_an_experimental_test_config(self):
        frozen = calibrate(report(count=20))
        self.assertEqual(frozen["status"], "frozen_for_independent_test_only")
        self.assertFalse(frozen["activation_readiness_established"])
        self.assertFalse(frozen["runtime_enable_allowed"])
        self.assertEqual(frozen["validation_metrics"]["s002"]["activated"], 0)

    def test_calibration_refuses_test_split(self):
        with self.assertRaisesRegex(ValueError, "validation"):
            calibrate(report("test"))

    def test_calibration_cannot_hide_non_targets_behind_a_bad_phrase_detector(self):
        scores = report()
        for row in scores["scores"]:
            if row["speaker_id"] != "s001":
                row["phrase_score"] = .05
        result = calibrate(scores, minimum=1)
        self.assertEqual(result["status"], "no_candidate_meets_validation_targets")
        self.assertNotIn("speaker_threshold", result)

    def test_no_separating_speaker_threshold_does_not_produce_config(self):
        scores = report()
        for row in scores["scores"]:
            row["speaker_score"] = .8
        self.assertEqual(calibrate(scores, minimum=1)["status"], "no_candidate_meets_validation_targets")

    def test_test_evaluation_uses_frozen_thresholds_without_tuning(self):
        frozen = calibrate(report(), minimum=1)
        before = fingerprint(frozen)
        measured = evaluate_test(report("test"), frozen)
        self.assertFalse(measured["threshold_selection_performed"])
        self.assertEqual(measured["speaker_threshold"], frozen["speaker_threshold"])
        self.assertEqual(fingerprint(frozen), before)
        self.assertEqual(measured["per_speaker"]["s001"]["activation_rate"], 1.)
        self.assertIsNone(measured["background_false_activations_per_hour"])
        self.assertFalse(measured["activation_readiness_established"])

    def test_independent_test_requires_complete_coverage(self):
        frozen = calibrate(report(count=20))
        with self.assertRaisesRegex(ValueError, "coverage"):
            evaluate_test(report("test", count=1), frozen)

    def test_each_calibration_evidence_key_blocks_test_leakage(self):
        validation = report()
        frozen = calibrate(validation, minimum=1)
        for field in ("sha256", "source_id", "session_id"):
            test = report("test")
            test["scores"][0][field] = validation["scores"][0][field]
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "leakage"):
                evaluate_test(test, frozen)

    def test_changed_models_or_enrollment_block_test_comparison(self):
        frozen = calibrate(report(), minimum=1)
        for change in ("models", "enrollment", "training_evidence"):
            test = report("test")
            if change == "models":
                test[change]["speaker"] = "different-model"
            else:
                test[change] = copy.deepcopy(test[change])
                test[change][0]["sha256"] = "other"
            with self.subTest(change=change), self.assertRaises(ValueError):
                evaluate_test(test, frozen)

    def test_invalid_numeric_scores_and_duplicate_rows_are_rejected(self):
        for value in (float("nan"), float("inf"), -1, 1.1, True, "0.9"):
            scores = report()
            scores["scores"][0]["phrase_score"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                calibrate(scores, minimum=1)
        scores = report()
        scores["scores"].append(scores["scores"][0])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_scores(scores, "validation")

    def test_invalid_grid_is_rejected(self):
        with self.assertRaises(ValueError):
            calibrate(report(), minimum=1, speaker_grid=(float("nan"),))

    def test_existing_evidence_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            write_new(path, {"first": 1})
            original = path.read_bytes()
            with self.assertRaises(FileExistsError):
                write_new(path, {"second": 2})
            self.assertEqual(path.read_bytes(), original)

    def test_collection_scores_only_target_enrollment_and_independent_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            records = []
            for speaker, split in (("s001", "train"), ("s002", "train"), ("s001", "validation")):
                key = speaker + split
                path = Path(directory) / key
                path.write_bytes(key.encode())
                records.append({**evidence(speaker, split, key), "audio_path": path,
                                "speaker_role": "target" if speaker == "s001" else "non_target_same_phrase",
                                "target_speaker": speaker == "s001"})
            encoder = Mock(return_value=[1., 0.])
            result = collect_scores(records[:2], records[2:], lambda _: .9, encoder, {"mock": True})
            self.assertEqual(encoder.call_count, 2)
            self.assertFalse(result["two_stage_evaluation_performed"])
            self.assertFalse(result["runtime_enable_allowed"])
            self.assertEqual(result["missing_household_speakers"], ["s002", "s003"])


class ActivationSessionTests(unittest.TestCase):
    def test_non_target_wake_is_rejected_but_conversation_after_target_wake_is_open(self):
        encoder = Mock(side_effect=[[0., 1.], [1., 0.]])
        phrase = Mock(return_value=.9)
        session = PersonalizedActivationSession(lambda audio: two_stage_decision(audio, [1., 0.], phrase, encoder, .5, .7))
        self.assertFalse(session.request_activation("non_target"))
        self.assertFalse(session.allows_conversation_turn())
        self.assertTrue(session.request_activation("target"))
        self.assertTrue(session.request_activation("anyone speaking later"))
        self.assertTrue(session.allows_conversation_turn())
        self.assertEqual(encoder.call_count, 2)
        self.assertEqual(phrase.call_count, 2)
        session.end_conversation()
        self.assertFalse(session.allows_conversation_turn())

    def test_manual_activation_does_not_need_models(self):
        decision = Mock(side_effect=RuntimeError("unavailable"))
        session = PersonalizedActivationSession(decision)
        session.activate_manually()
        self.assertTrue(session.allows_conversation_turn())
        self.assertTrue(session.request_activation("anyone"))
        decision.assert_not_called()

    def test_verification_exception_cannot_activate(self):
        session = PersonalizedActivationSession(Mock(side_effect=RuntimeError("unavailable")))
        self.assertFalse(session.request_activation("audio"))
        self.assertFalse(session.active)


if __name__ == "__main__":
    unittest.main()
