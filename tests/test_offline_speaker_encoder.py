"""Offline adapter contracts. Synthetic buffers/mock vectors are not accuracy evidence."""
import hashlib
import importlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training/hey_tars"))
import offline_speaker_encoder as adapter
from diagnose_speaker_validation import diagnose


def digest(data):
    return hashlib.sha256(data).hexdigest()


class OfflineSpeakerArtifactTests(unittest.TestCase):
    def test_import_has_no_download_or_model_load(self):
        with patch("urllib.request.urlopen") as network:
            importlib.reload(adapter)
        network.assert_not_called()

    def test_size_and_checksum_must_both_match(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "weights"
            path.write_bytes(b"weights")
            expected = {"size_bytes": 7, "sha256": digest(b"weights")}
            adapter.verify_artifact(path, expected)
            with self.assertRaisesRegex(ValueError, "size"):
                adapter.verify_artifact(path, {**expected, "size_bytes": 8})
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                adapter.verify_artifact(path, {**expected, "sha256": "0" * 64})

    def test_missing_checkpoint_needs_explicit_download(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(adapter.urllib.request, "urlopen") as network:
            with self.assertRaisesRegex(FileNotFoundError, "download-model"):
                adapter.prepare_checkpoint(directory)
        network.assert_not_called()

    def test_corrupt_existing_checkpoint_not_replaced_even_when_download_allowed(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(adapter.urllib.request, "urlopen") as network:
            path = Path(directory) / "embedding_model.ckpt"
            path.write_bytes(b"preserve me")
            with self.assertRaises(ValueError):
                adapter.prepare_checkpoint(directory, allow_download=True)
            self.assertEqual(path.read_bytes(), b"preserve me")
        network.assert_not_called()

    def test_verified_download_and_explicit_pin(self):
        data = b"weights"
        lock = {"repository": "speechbrain/example", "revision": "a" * 40,
                "artifacts": {"embedding_model.ckpt": {"size_bytes": len(data), "sha256": digest(data)}}}
        with tempfile.TemporaryDirectory() as directory, patch.object(adapter, "model_lock", return_value=lock), \
                patch.object(adapter.urllib.request, "urlopen", return_value=io.BytesIO(data)) as network:
            adapter.prepare_checkpoint(directory, allow_download=True)
            self.assertEqual((Path(directory) / "embedding_model.ckpt").read_bytes(), data)
            self.assertIn("/resolve/" + "a" * 40 + "/embedding_model.ckpt", network.call_args.args[0].full_url)
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_bad_download_never_published_and_temporary_file_removed(self):
        for payload in (b"bad", b"oversized"):
            with tempfile.TemporaryDirectory() as directory, \
                    patch.object(adapter.urllib.request, "urlopen", return_value=io.BytesIO(payload)):
                with self.assertRaises(ValueError):
                    adapter.download_artifact("https://example.com/weights", Path(directory) / "weights",
                                              {"size_bytes": 3, "sha256": digest(b"yes")})
                self.assertEqual(list(Path(directory).iterdir()), [])

    def test_concurrent_existing_file_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(adapter.urllib.request, "urlopen", return_value=io.BytesIO(b"new")):
            path = Path(directory) / "weights"
            path.write_bytes(b"old")
            with self.assertRaises(ValueError):
                adapter.download_artifact("https://example.com/weights", path,
                                          {"size_bytes": 3, "sha256": digest(b"new")})
            self.assertEqual(path.read_bytes(), b"old")

    def test_pcm_input_scaling_and_bad_format_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.wav"
            for rate, channels, silent in ((16000, 1, False), (8000, 1, False), (16000, 2, False), (16000, 1, True)):
                samples = np.zeros(8000, dtype="<i2") if silent else np.full(8000, 16384, dtype="<i2")
                with wave.open(str(path), "wb") as handle:
                    handle.setnchannels(channels)
                    handle.setsampwidth(2)
                    handle.setframerate(rate)
                    handle.writeframes(samples.tobytes())
                if rate == 16000 and channels == 1 and not silent:
                    np.testing.assert_allclose(adapter.read_pcm16(path), 0.5)
                else:
                    with self.assertRaises(ValueError):
                        adapter.read_pcm16(path)


class SpeakerDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def record(self, key, speaker="s001", split="train"):
        path = self.root / key
        path.write_bytes(key.encode())
        return {"speaker_id": speaker, "speaker_role": "target" if speaker == "s001" else "non_target_same_phrase",
                "target_speaker": speaker == "s001", "split": split, "sha256": digest(key.encode()),
                "source_id": key, "session_id": key, "audio_path": path}

    def test_diagnostic_is_not_activation_evaluation_or_threshold_selection(self):
        target = self.record("train")
        other = self.record("other", "s002")
        validation = self.record("validation", split="validation")
        encoder = Mock(return_value=[1., 0.])
        report = diagnose([target, other], [validation], encoder)
        self.assertTrue(report["speaker_model_inference_performed"])
        for field in ("phrase_model_inference_performed", "two_stage_evaluation_performed",
                      "threshold_selection_performed", "activation_readiness_established"):
            self.assertFalse(report[field])
        self.assertEqual(report["missing_household_speakers"], ["s002", "s003"])
        self.assertEqual(report["speaker_score_summary"]["s001"]["clips"], 1)
        self.assertNotIn("activate", report["validation_scores"][0])
        self.assertEqual([args.args[0] for args in encoder.call_args_list], [target["audio_path"], validation["audio_path"]])

    def test_test_clips_cannot_be_scored_as_validation(self):
        encoder = Mock()
        with self.assertRaises(ValueError):
            diagnose([self.record("train")], [self.record("test", split="test")], encoder)
        encoder.assert_not_called()

    def test_relabelled_training_audio_rejected_before_encoding(self):
        target = self.record("train")
        validation = {**target, "split": "validation"}
        encoder = Mock()
        with self.assertRaisesRegex(ValueError, "leakage"):
            diagnose([target], [validation], encoder)
        encoder.assert_not_called()

    def test_duplicate_evaluation_manifests_rejected(self):
        validation = self.record("validation", split="validation")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            diagnose([self.record("train")], [validation, validation], Mock())

    def test_changed_audio_during_inference_cannot_produce_report(self):
        target = self.record("train")
        validation = self.record("validation", split="validation")
        def encode(path):
            if path == validation["audio_path"]:
                path.write_bytes(b"changed")
            return [1., 0.]
        with self.assertRaisesRegex(ValueError, "changed during"):
            diagnose([target], [validation], encode)

    def test_invalid_model_vectors_cannot_produce_scores(self):
        for embedding in ([0., 0.], [float("nan"), 1.], [1., 0., 0.]):
            with self.subTest(embedding=embedding), self.assertRaises(ValueError):
                diagnose([self.record("train")], [self.record("validation", split="validation")],
                         Mock(side_effect=[[1., 0.], embedding]))


if __name__ == "__main__":
    unittest.main()
