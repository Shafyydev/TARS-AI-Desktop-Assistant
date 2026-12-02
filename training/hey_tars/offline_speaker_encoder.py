"""Pinned local ECAPA adapter. No network/model/microphone access at import.

Uses installed SpeechBrain modules and tensor-only checkpoint loading. Remote
Python and HyperPyYAML constructors are never executed. Downloads are explicit.
"""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import urllib.request
import wave

import numpy as np

LOCK_PATH = Path(__file__).with_name("speaker_model_lock.json")


def model_lock():
    return json.loads(LOCK_PATH.read_text(encoding="utf-8"))


def verify_artifact(path, expected):
    path = Path(path)
    if path.stat().st_size != expected["size_bytes"]:
        raise ValueError(f"Checkpoint size mismatch: {path.name}")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected["sha256"]:
        raise ValueError(f"Checkpoint SHA-256 mismatch: {path.name}")


def download_artifact(url, path, expected):
    """Publish a verified download without replacing an existing file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".speaker-", delete=False) as handle:
            temporary = Path(handle.name)
            request = urllib.request.Request(url, headers={"User-Agent": "TARS-offline-speaker/1"})
            with urllib.request.urlopen(request, timeout=60) as response:
                received = 0
                for chunk in iter(lambda: response.read(1024 * 1024), b""):
                    received += len(chunk)
                    if received > expected["size_bytes"]:
                        raise ValueError("Checkpoint download exceeded its pinned size.")
                    handle.write(chunk)
        verify_artifact(temporary, expected)
        try:
            os.link(temporary, path)
        except FileExistsError:
            verify_artifact(path, expected)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def prepare_checkpoint(directory, allow_download=False):
    lock = model_lock()
    directory = Path(directory)
    for name, expected in lock["artifacts"].items():
        path = directory / name
        if not path.exists():
            if not allow_download:
                raise FileNotFoundError(f"Missing {path}. Explicit --download-model is required to download pinned weights.")
            url = f"https://huggingface.co/{lock['repository']}/resolve/{lock['revision']}/{name}"
            download_artifact(url, path, expected)
        verify_artifact(path, expected)
    return directory


def read_pcm16(path):
    with wave.open(str(path), "rb") as handle:
        if (handle.getframerate(), handle.getnchannels(), handle.getsampwidth(), handle.getcomptype()) != (16000, 1, 2, "NONE"):
            raise ValueError("Speaker input must be 16 kHz, mono, uncompressed PCM16 WAV.")
        count = handle.getnframes()
        if not 4000 <= count <= 16000 * 30:
            raise ValueError("Speaker input must contain 0.25 to 30 seconds of audio.")
        samples = np.frombuffer(handle.readframes(count), dtype="<i2")
    if samples.size != count or not np.any(samples):
        raise ValueError("Speaker input is incomplete or silent.")
    return samples.astype(np.float32) / 32768.0


class OfflineSpeakerEncoder:
    def __init__(self, directory):
        # This constructor never downloads. All files must already be verified.
        directory = prepare_checkpoint(directory)
        import torch
        from speechbrain.lobes.features import Fbank
        from speechbrain.lobes.models.ECAPA_TDNN import ECAPA_TDNN
        from speechbrain.processing.features import InputNormalization

        self.torch = torch
        self.features = Fbank(n_mels=80).eval()
        self.feature_norm = InputNormalization(norm_type="sentence", std_norm=False).eval()
        self.model = ECAPA_TDNN(input_size=80, channels=[1024, 1024, 1024, 1024, 3072],
                               kernel_sizes=[5, 3, 3, 3, 1], dilations=[1, 2, 3, 4, 1],
                               attention_channels=128, lin_neurons=192).eval()
        state = torch.load(directory / "embedding_model.ckpt", map_location="cpu", weights_only=True)
        if not isinstance(state, dict) or not state or any(not isinstance(v, torch.Tensor) or not torch.isfinite(v).all() for v in state.values()):
            raise ValueError("Checkpoint must contain a finite tensor state dictionary.")
        self.model.load_state_dict(state, strict=True)
        stats = torch.load(directory / "mean_var_norm_emb.ckpt", map_location="cpu", weights_only=True)
        self.embedding_norm = InputNormalization(norm_type="global", std_norm=False).eval()
        mean, std = stats["glob_mean"], stats["glob_std"]
        if (not isinstance(mean, torch.Tensor) or not isinstance(std, torch.Tensor)
                or tuple(mean.shape) != (192,) or tuple(std.shape) != (1,)
                or not torch.isfinite(mean).all() or not torch.isfinite(std).all() or not (std > 0).all()):
            raise ValueError("Invalid pinned embedding normalization statistics.")
        self.embedding_norm.glob_mean, self.embedding_norm.glob_std = mean, std

    def __call__(self, path):
        torch = self.torch
        signal = torch.from_numpy(read_pcm16(path)).unsqueeze(0)
        lengths = torch.ones(1)
        with torch.inference_mode():
            features = self.feature_norm(self.features(signal), lengths)
            embedding = self.embedding_norm(self.model(features, lengths), lengths)
        result = embedding.detach().cpu().numpy().reshape(-1)
        if result.shape != (192,) or not np.isfinite(result).all() or np.linalg.norm(result) <= 0:
            raise ValueError("Speaker model returned an invalid embedding.")
        return result
