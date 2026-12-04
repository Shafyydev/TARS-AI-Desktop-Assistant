"""Two-stage wake stream primitives; no model loading, mic access or activation on import.

Callers must complete the production evidence gate and a separate human review
before attaching these primitives to the live assistant. This module does not
make that readiness decision.
"""
import math
import queue
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

RATE, CHUNK, WINDOW = 16000, 1280, 48000


class TrialDetector:
    """Stream phrase frames, then compare a recent three-second speaker window."""
    def __init__(self, phrase, speaker, phrase_threshold=.1, speaker_threshold=.55):
        if (not math.isfinite(phrase_threshold) or not 0 <= phrase_threshold <= 1
                or not math.isfinite(speaker_threshold) or not -1 <= speaker_threshold <= 1):
            raise ValueError("Invalid wake thresholds.")
        self.phrase, self.speaker = phrase, speaker
        self.phrase_threshold, self.speaker_threshold = phrase_threshold, speaker_threshold
        self.blocks = deque()
        self.samples = 0
        self.above = False
        self.ready = False

    def process(self, frame):
        audio = np.asarray(frame)
        if audio.dtype != np.int16 or audio.shape != (CHUNK,):
            raise ValueError("Invalid microphone frame.")
        self.blocks.append(audio.copy())
        self.samples += len(audio)
        while sum(len(block) for block in self.blocks) - len(self.blocks[0]) >= WINDOW:
            self.blocks.popleft()
        score = float(self.phrase(audio))
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("Phrase model returned an invalid score.")
        self.ready = self.samples >= WINDOW
        above = score >= self.phrase_threshold
        trigger = self.ready and above and not self.above
        self.above = above
        if not trigger:
            return None
        window = np.concatenate(tuple(self.blocks))[-WINDOW:]
        similarity = float(self.speaker(window))
        if not math.isfinite(similarity) or not -1 <= similarity <= 1:
            raise ValueError("Speaker model returned an invalid score.")
        return similarity >= self.speaker_threshold


class PyAudioWakeSource:
    """Bounded local input with overflow detection; no audio is retained."""
    def __init__(self, mic_index=None):
        import pyaudio
        self._pa = pyaudio.PyAudio()
        self._stream = None
        self._frames = queue.Queue(maxsize=100)
        self._invalid = threading.Event()
        self._closed = False

        def callback(data, frame_count, time_info, flags):
            if flags or frame_count != CHUNK or len(data) != CHUNK * 2:
                self._invalid.set()
                return None, pyaudio.paAbort
            try:
                self._frames.put_nowait(data)
            except queue.Full:
                self._invalid.set()
                return None, pyaudio.paAbort
            return None, pyaudio.paContinue

        try:
            device = (self._pa.get_default_input_device_info() if mic_index is None
                      else self._pa.get_device_info_by_index(mic_index))
            self.device_name = device.get('name')
            if not isinstance(self.device_name, str) or not self.device_name.strip():
                raise ValueError('Microphone device identity is unavailable.')
            settings = {'format': pyaudio.paInt16, 'channels': 1, 'rate': RATE,
                        'input': True, 'frames_per_buffer': CHUNK,
                        'stream_callback': callback, 'start': True}
            if mic_index is not None:
                settings['input_device_index'] = mic_index
            self._stream = self._pa.open(**settings)
        except Exception:
            self._pa.terminate()
            raise

    def check_health(self):
        if self._closed or self._invalid.is_set():
            raise RuntimeError("Microphone stream is interrupted or closed.")

    def read_frame(self):
        self.check_health()
        try:
            data = self._frames.get(timeout=.5)
        except queue.Empty as exc:
            raise RuntimeError("Microphone did not supply audio.") from exc
        self.check_health()
        if len(data) != CHUNK * 2:
            raise RuntimeError("Microphone returned an incomplete frame.")
        return np.frombuffer(data, dtype='<i2').copy()

    def close(self):
        if self._closed:
            return
        self._closed = True
        failure = None
        if self._stream is not None:
            try:
                self._stream.stop_stream()
            except Exception as exc:
                failure = exc
            try:
                self._stream.close()
            except Exception as exc:
                failure = failure or exc
        try:
            self._pa.terminate()
        except Exception as exc:
            failure = failure or exc
        if self._invalid.is_set():
            failure = failure or RuntimeError("Microphone audio was interrupted.")
        if failure is not None:
            raise RuntimeError("Microphone stream could not be closed.") from failure


class PreparedWakeEngine:
    """Prepared detector dependencies; does not authorize live use by itself."""
    def __init__(self, phrase_scorer, speaker_encoder, centroids, embed_samples,
                 *, phrase_threshold, speaker_threshold, expected_device=None, source_factory=PyAudioWakeSource):
        if len(centroids) != 2:
            raise ValueError("The speaker candidate requires two centroids.")
        normalized = []
        for centroid in centroids:
            value = np.asarray(centroid, dtype=np.float64)
            length = float(np.linalg.norm(value))
            if value.ndim != 1 or not value.size or not np.isfinite(value).all() or not math.isfinite(length) or length <= 0:
                raise ValueError("Invalid speaker centroid.")
            normalized.append(value / length)
        if normalized[0].shape != normalized[1].shape:
            raise ValueError("Speaker centroid dimensions differ.")
        # Reuse threshold checks even when the first audio frame is not yet available.
        TrialDetector(lambda _: 0., lambda _: 0., phrase_threshold, speaker_threshold)
        self.phrase_scorer, self.speaker_encoder = phrase_scorer, speaker_encoder
        self.centroids, self.embed_samples = tuple(normalized), embed_samples
        self.phrase_threshold, self.speaker_threshold = phrase_threshold, speaker_threshold
        self.expected_device = expected_device
        self.source_factory = source_factory

    def wait(self, *, is_muted, timeout, mic_index=None):
        """Listen for one wake event and release the microphone before returning."""
        try:
            if is_muted():
                return "muted"
            self.phrase_scorer._reset()
            with tempfile.TemporaryDirectory(prefix="tars_wake_speaker_") as folder:
                path = Path(folder) / 'speaker.wav'
                def phrase(frame):
                    prediction = self.phrase_scorer.model.predict(frame)
                    if not isinstance(prediction, dict) or self.phrase_scorer.name not in prediction:
                        raise ValueError("Phrase score unavailable.")
                    return prediction[self.phrase_scorer.name]
                def speaker(frame):
                    try:
                        vector = np.asarray(self.embed_samples(frame.astype(np.float64) / 32768., self.speaker_encoder, path))
                    finally:
                        path.unlink(missing_ok=True)
                    if vector.shape != self.centroids[0].shape or not np.isfinite(vector).all():
                        raise ValueError("Invalid speaker embedding.")
                    norm = float(np.linalg.norm(vector))
                    if not math.isfinite(norm) or norm <= 0:
                        raise ValueError("Invalid speaker embedding.")
                    vector = vector / norm
                    return float(np.clip(max(np.dot(c, vector) for c in self.centroids), -1, 1))
                detector = TrialDetector(phrase, speaker, self.phrase_threshold, self.speaker_threshold)
                source = self.source_factory(mic_index=mic_index)
                if self.expected_device is not None and getattr(source, 'device_name', None) != self.expected_device:
                    source.close()
                    return 'unavailable'
                return wait_for_wake(source, detector, is_muted=is_muted, timeout=timeout)
        except Exception:
            return "unavailable"


def wait_for_wake(source, detector, *, is_muted, timeout, clock=time.monotonic):
    """Process an already-open source; always close it on match, mute, or error.

    The source supplies read_frame(), check_health(), and close(), and bounds each read so
    mute and timeout checks remain responsive. Only an explicit True detection
    can return a match; audio errors never activate a conversation.
    """
    result = "unavailable"
    try:
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("A finite positive wake timeout is required.")
        deadline = clock() + timeout
        while clock() < deadline:
            if is_muted():
                result = "muted"
                break
            source.check_health()
            frame = source.read_frame()
            if is_muted():
                result = "muted"
                break
            outcome = detector.process(frame)
            source.check_health()
            if is_muted():
                result = "muted"
                break
            if outcome is True:
                result = "matched"
                break
        else:
            result = "timeout"
    except Exception:
        result = "unavailable"
    finally:
        try:
            source.close()
        except Exception:
            result = "unavailable"
    return result
