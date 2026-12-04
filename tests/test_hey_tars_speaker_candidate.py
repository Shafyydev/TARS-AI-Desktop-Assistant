import hashlib
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training" / "hey_tars"))
from experimental_speaker_candidate import build_centroids, score_candidate


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "clip.wav"
        samples = (np.sin(np.arange(16000) * .1) * 12000).astype("<i2")
        with wave.open(str(self.path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(16000)
            out.writeframes(samples.tobytes())
        self.digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.entry = {"audio_path": self.path, "sha256": self.digest, "split": "train",
                      "speaker_id": "s001", "speaker_role": "target", "target_speaker": True}

    @staticmethod
    def encoder(path):
        with wave.open(str(path), "rb") as source:
            a = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(float)
        return np.array([np.mean(np.abs(a)), np.std(a), 1.0])

    def test_candidate_is_repeatable_and_scores_matching_audio(self):
        first = build_centroids([self.entry], self.encoder)
        second = build_centroids([self.entry], self.encoder)
        for a, b in zip(first, second):
            np.testing.assert_array_equal(a, b)
        self.assertGreater(score_candidate(self.path, self.digest, first, self.encoder), .99)

    def test_rejects_untrusted_or_duplicate_enrollment_and_bad_audio(self):
        with self.assertRaises(ValueError):
            build_centroids([{**self.entry, "split": "test"}], self.encoder)
        with self.assertRaises(ValueError):
            build_centroids([self.entry, self.entry], self.encoder)
        with self.assertRaises(ValueError):
            score_candidate(self.path, "0" * 64, (np.ones(3), np.ones(3)), self.encoder)


if __name__ == "__main__":
    unittest.main()
