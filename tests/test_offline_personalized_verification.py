"""Algorithm contract tests. Mock embeddings are not human model results."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training" / "hey_tars"))
from offline_personalized_verification import audit_inputs, enroll_s001, select_inputs, two_stage_decision


def record(speaker="s001", split="train", key="a"):
    return dict(speaker_id=speaker, split=split, speaker_role="target" if speaker == "s001" else "non_target_same_phrase",
                target_speaker=speaker == "s001", sha256=key, source_id=key, session_id=key, audio_path=Path(key))


class OfflinePersonalizedVerificationTests(unittest.TestCase):
    def test_enrollment_uses_only_target_train_and_normalizes_individual_vectors(self):
        model = Mock(side_effect=[[5., 0.], [0., 1.]])
        np.testing.assert_allclose(enroll_s001([record(key="a"), record(key="b")], model), [2**-0.5, 2**-0.5])
        for entry in (record(split="validation"), record(speaker="s002")):
            with self.assertRaises(ValueError):
                enroll_s001([entry], Mock())

    def test_phrase_rejection_skips_speaker_encoder(self):
        encoder = Mock(side_effect=AssertionError("Must not run after phrase rejection"))
        decision = two_stage_decision(Path("clip"), [1., 0.], lambda _: 0.1, encoder, 0.5, 0.7)
        self.assertFalse(decision["activate"])
        self.assertIsNone(decision["speaker_score"])
        encoder.assert_not_called()

    def test_matching_phrase_still_needs_matching_speaker(self):
        accept = two_stage_decision(Path("clip"), [1., 0.], lambda _: 0.9, lambda _: [1., 0.], 0.5, 0.7)
        reject = two_stage_decision(Path("clip"), [1., 0.], lambda _: 0.9, lambda _: [0., 1.], 0.5, 0.7)
        self.assertTrue(accept["activate"])
        self.assertFalse(reject["activate"])

    def test_invalid_embeddings_scores_and_thresholds_cannot_activate(self):
        for embedding in ([0., 0.], [float("nan"), 0.], [[1., 0.]], [1., 0., 0.]):
            with self.subTest(embedding=embedding), self.assertRaises(ValueError):
                two_stage_decision(Path("clip"), [1., 0.], lambda _: 0.9, lambda _: embedding, 0.5, 0.7)
        for score, threshold in ((float("nan"), 0.5), (1.2, 0.5), (0.9, float("nan"))):
            with self.assertRaises(ValueError):
                two_stage_decision(Path("clip"), [1., 0.], lambda _: score, lambda _: [1., 0.], threshold, 0.7)

    def test_leakage_blocked_for_every_evidence_key(self):
        for field in ("sha256", "source_id", "session_id"):
            train, validation = record(), record(split="validation", key="b")
            validation[field] = train[field]
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "leakage"):
                select_inputs([train], [validation])
        with self.assertRaises(ValueError):
            select_inputs([record()], [record(key="b")], split="train")

    def test_missing_family_validation_is_reported_without_model_claim(self):
        report = audit_inputs([record(), record(speaker="s002", key="c")], [record(split="validation", key="b")])
        self.assertEqual(report["missing_household_speakers"], ["s002", "s003"])
        self.assertEqual(report["enrollment_train_clips"], 1)
        self.assertFalse(report["model_inference_performed"])
        self.assertFalse(report["activation_readiness_established"])


if __name__ == "__main__":
    unittest.main()
