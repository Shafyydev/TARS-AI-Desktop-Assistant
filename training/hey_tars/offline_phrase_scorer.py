"""Frozen experimental Hey TARS inference, isolated per clip; never a mic loop."""
import importlib.metadata
import json
from pathlib import Path

import numpy as np

if __package__:
    from .offline_speaker_encoder import read_pcm16, verify_artifact
else:
    from offline_speaker_encoder import read_pcm16, verify_artifact


def phrase_lock():
    return json.loads(Path(__file__).with_name("phrase_model_lock.json").read_text(encoding="utf-8"))


class OfflinePhraseScorer:
    def __init__(self, model_path, feature_directory=None):
        lock = phrase_lock()
        verify_artifact(model_path, lock["model"])
        if importlib.metadata.version("openwakeword") != lock["openwakeword_version"]:
            raise ValueError("The phrase pipeline requires the reviewed openwakeword version in its lock.")
        import openwakeword
        from openwakeword.model import Model
        directory = Path(feature_directory) if feature_directory else Path(openwakeword.__file__).parent / "resources/models"
        for name, expected in lock["feature_files_observed_locally"].items():
            verify_artifact(directory / name, expected)
        self.model = Model(wakeword_models=[str(Path(model_path).resolve())], inference_framework="onnx",
                           melspec_model_path=str(directory / "melspectrogram.onnx"),
                           embedding_model_path=str(directory / "embedding_model.onnx"), ncpu=1)
        if len(self.model.models) != 1:
            raise ValueError("Expected one explicit Hey TARS model; no bundled substitute is allowed.")
        self.name = next(iter(self.model.models))

    def _reset(self):
        self.model.reset()
        # openWakeWord 0.6.0 seeds its initial feature buffer with random noise.
        # Replace it with a fixed silent warm-up for reproducible independent
        # clip diagnostics. This is explicitly part of the locked pipeline.
        self.model.preprocessor.feature_buffer = self.model.preprocessor._get_embeddings(np.zeros(64000, dtype=np.int16))

    def __call__(self, path):
        pcm = np.rint(read_pcm16(path) * 32768).astype(np.int16)
        padded = np.pad(pcm, (16000, 16000))
        self._reset()
        scores = []
        try:
            for start in range(0, len(padded), 1280):
                chunk = padded[start:start + 1280]
                if len(chunk) < 1280:
                    chunk = np.pad(chunk, (0, 1280 - len(chunk)))
                prediction = self.model.predict(chunk)
                if self.name not in prediction:
                    raise ValueError("Phrase model returned no score for the pinned classifier.")
                score = float(prediction[self.name])
                if not np.isfinite(score) or not 0 <= score <= 1:
                    raise ValueError("Invalid phrase-model score.")
                scores.append(score)
        finally:
            self._reset()
        return max(scores)
