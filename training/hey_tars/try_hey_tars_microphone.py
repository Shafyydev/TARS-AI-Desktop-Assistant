"""Manual, local microphone diagnostic. Never opens apps or activates TARS.

Click Start to grant this diagnostic microphone access. Audio is discarded
when the window closes; temporary speaker-scoring WAVs are removed immediately.
This is not a production-readiness test or an authentication mechanism.
"""
import argparse
import math
import queue
import tempfile
import threading
import wave
from collections import deque
from pathlib import Path

import numpy as np

from experimental_speaker_candidate import build_centroids, _embed_samples
from offline_personalized_verification import load_collection, unit_vector
from offline_phrase_scorer import OfflinePhraseScorer
from offline_speaker_encoder import OfflineSpeakerEncoder
from validate_personalized_activation_dataset import parse_bool

RATE, CHUNK, WINDOW = 16000, 1280, 48000


def save_summary(path, counts):
    """Preserve only aggregate event counts; never overwrite an earlier trial."""
    import json
    with Path(path).open('x', encoding='utf-8') as output:
        json.dump({'report_type': 'manual_microphone_trial_counts',
                   'matches': counts['matches'], 'voice_rejections': counts['voice_rejections'],
                   'interrupted': counts['interrupted'], 'recorded_audio_saved': False,
                   'production_readiness': False}, output)


class TrialDetector:
    """Stream phrase frames, then compare a recent 3-second speaker window."""
    def __init__(self, phrase, speaker, phrase_threshold=.1, speaker_threshold=.55):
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


def launch(training_manifest, speaker_model_dir, phrase_model, summary_path=None):
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Hey TARS microphone test")
    root.geometry("560x300")
    frame = ttk.Frame(root, padding=20)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Hey TARS microphone test", font=("Segoe UI", 17)).pack(anchor="w")
    ttk.Label(frame, text="This is a test only. It will not run commands or open apps.\n"
              "Click Start, wait until ready, then say Hey TARS.").pack(anchor="w", pady=12)
    status = tk.StringVar(value="Not listening. Click Start when ready.")
    ttk.Label(frame, textvariable=status, wraplength=500).pack(anchor="w", pady=10)
    events = queue.Queue()
    stop = threading.Event()
    state = {"started": False, "closing": False}

    def worker():
        pa = stream = None
        counts = {'matches': 0, 'voice_rejections': 0, 'interrupted': False}
        try:
            import pyaudio
            import torch
            torch.set_num_threads(2)
            events.put("Loading voice models. Please wait...")
            training = load_collection(training_manifest)
            enrollment = [e for e in training if e.get("split") == "train" and e.get("speaker_id") == "s001"
                          and e.get("speaker_role") == "target" and parse_bool(e.get("target_speaker")) is True]
            encoder = OfflineSpeakerEncoder(speaker_model_dir)
            centroids = build_centroids(enrollment, encoder)
            scorer = OfflinePhraseScorer(phrase_model)
            scorer._reset()
            if stop.is_set():
                return
            frames = queue.Queue(maxsize=100)
            overflow = threading.Event()
            def callback(data, frame_count, time_info, flags):
                if flags or frame_count != CHUNK or len(data) != 2 * CHUNK:
                    overflow.set()
                try:
                    frames.put_nowait(data)
                except queue.Full:
                    overflow.set()
                return (None, pyaudio.paContinue)

            with tempfile.TemporaryDirectory(prefix="tars_mic_trial_") as folder:
                path = Path(folder) / "speaker.wav"
                def phrase(audio):
                    prediction = scorer.model.predict(audio)
                    if not isinstance(prediction, dict) or scorer.name not in prediction:
                        raise ValueError("Phrase score unavailable.")
                    return prediction[scorer.name]
                def speaker(audio):
                    try:
                        vector = _embed_samples(audio.astype(np.float64) / 32768., encoder, path)
                    finally:
                        path.unlink(missing_ok=True)
                    return float(np.clip(max(np.dot(unit_vector(c), vector) for c in centroids), -1, 1))
                detector = TrialDetector(phrase, speaker)
                pa = pyaudio.PyAudio()
                stream = pa.open(format=pyaudio.paInt16, channels=1, rate=RATE, input=True,
                                 frames_per_buffer=CHUNK, stream_callback=callback, start=True)
                events.put("Listening. Please wait a few seconds before speaking...")
                announced_ready = False
                while not stop.is_set():
                    if overflow.is_set():
                        raise RuntimeError("Audio was interrupted. Stop and retry the test.")
                    try:
                        data = frames.get(timeout=.2)
                    except queue.Empty:
                        continue
                    result = detector.process(np.frombuffer(data, dtype='<i2'))
                    if overflow.is_set():
                        raise RuntimeError("Audio was interrupted. Stop and retry the test.")
                    if detector.ready and not announced_ready:
                        events.put("Ready. Say Hey TARS now.")
                        announced_ready = True
                    if result is not None:
                        if result:
                            counts['matches'] += 1
                            events.put(f"Matched your voice {counts['matches']} time(s). You can say Hey TARS again.")
                        else:
                            counts['voice_rejections'] += 1
                            events.put(f"Possible wake phrase, but voice did not match. Matches so far: {counts['matches']}.")
        except Exception as exc:
            counts['interrupted'] = True
            events.put(f"Test stopped: {exc}")
        finally:
            if stream is not None:
                stream.stop_stream()
                stream.close()
            if pa is not None:
                pa.terminate()
            if summary_path is not None:
                try:
                    save_summary(summary_path, counts)
                except Exception as exc:
                    events.put(f"Could not save the test count: {exc}")
            events.put("__finished__")

    def start():
        if not state['started']:
            if summary_path is not None and Path(summary_path).exists():
                status.set('Test count already exists. Use a new test output path.')
                return
            state['started'] = True
            start_button.configure(state='disabled')
            threading.Thread(target=worker, daemon=True).start()

    def close():
        state['closing'] = True
        stop.set()
        status.set("Stopping the microphone...")
        if not state['started']:
            root.destroy()

    def poll():
        try:
            while True:
                event = events.get_nowait()
                if event == '__finished__':
                    if state['closing']:
                        root.destroy()
                        return
                    start_button.configure(state='normal')
                    state['started'] = False
                    stop.clear()
                else:
                    status.set(event)
        except queue.Empty:
            pass
        root.after(100, poll)

    start_button = ttk.Button(frame, text="Start test", command=start)
    start_button.pack(anchor="w")
    ttk.Button(frame, text="Stop and close", command=close).pack(anchor="w", pady=8)
    root.protocol("WM_DELETE_WINDOW", close)
    root.after(100, poll)
    root.mainloop()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--training-manifest', required=True)
    parser.add_argument('--speaker-model-dir', required=True)
    parser.add_argument('--phrase-model', required=True)
    parser.add_argument('--summary-path', help='Optional new local JSON file for counts only; never audio.')
    args = parser.parse_args()
    launch(args.training_manifest, args.speaker_model_dir, args.phrase_model, args.summary_path)
