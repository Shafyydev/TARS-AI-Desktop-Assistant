"""Regression tests verifying all Rank 1 Hey TARS wake-word training & evaluation fixes."""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.request
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "training" / "hey_tars"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from acquire_piper_voices import APPROVED_VOICES, REJECTED_VOICES
from evaluate_experimental_model import compute_threshold_metrics, evaluate_negative_stream
from feature_windowing import (
    DEFAULT_CONFUSABLE_PHRASES,
    EMBEDDING_DIM,
    SAMPLE_RATE,
    WINDOW_FRAMES,
    WINDOW_SAMPLES,
    ShuffledMmapBatchGenerator,
    assert_experiment_split_isolation,
    build_feature_windows_from_wavs,
    build_validation_feature_stream,
    create_silence_onset_clip,
    default_openwakeword_embed_sequence,
    set_deterministic_seed,
    slice_audio_windows,
)
from generate_confusable_negatives import build_confusable_phrase_list, resolve_voice_split_map
from mine_hard_negatives import mine_train_hard_negatives
from prepare_openwakeword_experiment import stage_experiment
from run_train import patch_openwakeword_train_source


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> float:
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(samples, dtype=np.int16)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(arr.tobytes())
    return arr.size / float(sample_rate)


def _tone(duration_s: float, freq_hz: float = 440.0, amp: float = 1200.0) -> np.ndarray:
    n = int(round(duration_s * SAMPLE_RATE))
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    return (np.sin(2.0 * np.pi * freq_hz * t) * amp).astype(np.int16)


def _deterministic_mock_embed_sequence(audio_int16: np.ndarray) -> np.ndarray:
    """Fast deterministic frame embedder matching openWakeWord's 80ms frame cadence."""
    arr = np.asarray(audio_int16, dtype=np.float32).reshape(-1)
    step = 1280
    n_frames = max(1, (arr.size - 12400) // step) if arr.size > 12400 else max(1, arr.size // step)
    out = np.zeros((n_frames, EMBEDDING_DIM), dtype=np.float32)
    for i in range(n_frames):
        s = min(max(0, i * step), max(0, arr.size - step))
        chunk = arr[s : s + step]
        rms = float(np.sqrt(np.mean(chunk ** 2))) / 32768.0 if chunk.size else 0.0
        out[i, 0] = rms + 0.05  # strictly non-zero embedding even on silence
        out[i, 1] = float(np.mean(np.abs(np.diff(chunk)))) / 32768.0 if chunk.size > 1 else 0.01
        out[i, 2:] = 0.02 + (i % 5) * 0.005
    return out


class TestHeyTarsRank1Remediation(unittest.TestCase):
    def test_01_train_val_test_isolation_excludes_test_and_uses_real_val_features(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            pos_dir = temp / "raw" / "positive"
            neg_dir = temp / "raw" / "negative"

            # Create train, validation, and test positives (both clean & augmented in train)
            pos_entries = []
            for idx, (split, voice, path_rel, method, aug) in enumerate([
                ("train", "en_US-joe-medium", "piper_clean/positive_piper_en_US-joe-medium_0000.wav", "synthetic_tts", False),
                ("train", "en_US-joe-medium", "piper_augmented/positive_piper_en_US-joe-medium_0000_aug_0.wav", "synthetic_augmentation", True),
                ("validation", "en_US-kristin-medium", "piper_clean/positive_piper_en_US-kristin-medium_0000.wav", "synthetic_tts", False),
                ("test", "en_US-norman-medium", "piper_clean/positive_piper_en_US-norman-medium_0000.wav", "synthetic_tts", False),
            ]):
                p = pos_dir / path_rel
                dur = _write_wav(p, _tone(0.9, 520.0 + idx * 45.0))
                pos_entries.append({
                    "id": hashlib.sha256(path_rel.encode()).hexdigest()[:16],
                    "path": path_rel,
                    "label": "positive",
                    "split": split,
                    "source_id": f"piper:{voice}:0",
                    "speaker_id": voice,
                    "duration_seconds": dur,
                    "sha256": _sha256_file(p),
                    "license": "CC0",
                    "acquisition_method": method,
                })
            pos_manifest = temp / "pos_manifest.json"
            pos_manifest.write_text(json.dumps({"root_dir": "raw/positive", "entries": pos_entries}), encoding="utf-8")

            # Long negative recordings (6.0s > 2.0s truncation boundary) + confusable negative + MUSAN
            speech_entries = []
            for split, spk, freq in [("train", "101", 300.0), ("validation", "202", 410.0), ("test", "303", 750.0)]:
                rel = f"librispeech/{split}/{spk}_clip.wav"
                p = neg_dir / rel
                dur = _write_wav(p, _tone(6.0, freq))
                speech_entries.append({
                    "id": hashlib.sha256(rel.encode()).hexdigest()[:16],
                    "path": rel,
                    "label": "negative",
                    "split": split,
                    "source_id": f"librispeech:{spk}",
                    "speaker_id": spk,
                    "duration_seconds": dur,
                    "sha256": _sha256_file(p),
                    "license": "CC BY 4.0",
                })
            libri_manifest = temp / "librispeech_manifest.json"
            libri_manifest.write_text(json.dumps({"root_dir": "raw/negative", "entries": speech_entries}), encoding="utf-8")

            musan_entries = []
            for split, idx, amp in [("train", 0, 500.0), ("validation", 1, 550.0), ("test", 2, 600.0)]:
                rel = f"musan_noise/noise_{split}_{idx}.wav"
                p = neg_dir / rel
                dur = _write_wav(p, _tone(4.5, 190.0, amp=amp))
                musan_entries.append({
                    "id": hashlib.sha256(rel.encode()).hexdigest()[:16],
                    "path": rel,
                    "label": "negative",
                    "split": split,
                    "source_id": rel,
                    "speaker_id": None,
                    "duration_seconds": dur,
                    "sha256": _sha256_file(p),
                    "license": "CC BY 4.0 / public domain",
                })
            musan_manifest = temp / "musan_manifest.json"
            musan_manifest.write_text(json.dumps({"root_dir": "raw/negative", "entries": musan_entries}), encoding="utf-8")

            conf_entries = []
            for idx, (split, spk, fname) in enumerate([
                ("train", "en_US-joe-medium", "train/negative_confusable_joe_0000.wav"),
                ("validation", "en_US-kristin-medium", "validation/negative_confusable_kristin_0000.wav"),
                ("test", "en_US-norman-medium", "test/negative_confusable_norman_0000.wav"),
            ]):
                p = neg_dir / "confusable" / fname
                dur = _write_wav(p, _tone(0.8, 350.0 + idx * 35.0))
                conf_entries.append({
                    "id": hashlib.sha256(fname.encode()).hexdigest()[:16],
                    "path": f"confusable/{fname}",
                    "label": "negative",
                    "split": split,
                    "source_id": f"confusable_piper:{spk}:0",
                    "speaker_id": spk,
                    "phrase": "hey jars",
                    "duration_seconds": dur,
                    "sha256": _sha256_file(p),
                    "license": "CC0",
                    "acquisition_method": "synthetic_confusable_tts",
                })
            conf_manifest = temp / "confusable_manifest.json"
            conf_manifest.write_text(json.dumps({"root_dir": "raw/negative", "entries": conf_entries}), encoding="utf-8")

            exp_dir = temp / "experiments" / "exp1"
            report = stage_experiment(
                repo_root=temp,
                positive_manifest_path=pos_manifest,
                negative_manifest_paths=[libri_manifest, musan_manifest, conf_manifest],
                background_manifest_path=musan_manifest,
                output_dir=exp_dir,
                model_name="m_test",
                steps=200,
                augmentation_rounds=4,
                require_validation=True,
                require_augmented=True,
                enforce_positive_speaker_isolation=True,
                embed_sequence_fn=_deterministic_mock_embed_sequence,
            )

            # Assert held-out test entries never touched staged training/validation artifacts
            self.assertEqual(report["positive_test_staged"], 0)
            self.assertEqual(report["negative_test_staged"], 0)
            self.assertEqual(report["positive_test_excluded"], 1)
            self.assertEqual(report["negative_test_excluded"], 3)
            self.assertEqual(report["validation_mode"], "strict_heldout_validation")
            self.assertEqual(report["positive_augmented_train"], 1)
            self.assertEqual(report["negative_confusable_train"], 1)
            self.assertEqual(report["background_train_count"], 1)
            self.assertGreater(report["synthetic_rirs_count"], 0)

            # Verify `positive_test` and `negative_test` dirs ONLY hold `validation` clips, never `test`
            pos_val_names = [p.name for p in (exp_dir / "m_test" / "positive_test").glob("*.wav")]
            self.assertEqual(len(pos_val_names), 1)
            self.assertIn("kristin", pos_val_names[0])
            self.assertNotIn("norman", " ".join(pos_val_names))

            neg_val_names = [p.name for p in (exp_dir / "m_test" / "negative_test").glob("*.wav")]
            self.assertTrue(any("202_clip" in n for n in neg_val_names))
            self.assertFalse(any("303_clip" in n or "norman" in n for n in neg_val_names))

            # Verify validation features are genuinely non-zero (no np.zeros stubbing)
            val_fp = np.load(exp_dir / "false_positive_validation_features.npy")
            self.assertEqual(val_fp.ndim, 2)
            self.assertEqual(val_fp.shape[1], EMBEDDING_DIM)
            self.assertTrue(np.any(val_fp != 0))
            self.assertGreater(report["validation_real_audio_seconds"], 9.0)

            # Verify YAML carries real val_set_hrs, RIRs, background_paths, continuous_negatives, and confusable phrases
            cfg = yaml.safe_load((exp_dir / "m_test.yml").read_text(encoding="utf-8"))
            self.assertAlmostEqual(cfg["val_set_hrs"], report["validation_real_audio_hours"], places=4)
            self.assertTrue(cfg["background_paths"])
            self.assertTrue(cfg["rir_paths"])
            self.assertIn("continuous_negatives", cfg["feature_data_files"])
            self.assertGreaterEqual(cfg["augmentation_rounds"], 4)
            for req_phrase in DEFAULT_CONFUSABLE_PHRASES:
                self.assertIn(req_phrase, cfg["custom_negative_phrases"])

            # Verify verify_staged_positive_clips passes cleanly and rejects zeroed val_fp
            res_ok = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "verify_staged_positive_clips.py"),
                    "--experiment-dir",
                    str(exp_dir),
                    "--model-name",
                    "m_test",
                    "--require-augmented",
                    "--require-validation",
                ],
                text=True,
                capture_output=True,
            )
            self.assertEqual(res_ok.returncode, 0, res_ok.stderr)

            np.save(exp_dir / "false_positive_validation_features.npy", np.zeros((200, 96), dtype=np.float32))
            res_bad = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "verify_staged_positive_clips.py"),
                    "--experiment-dir",
                    str(exp_dir),
                    "--model-name",
                    "m_test",
                ],
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(res_bad.returncode, 0)
            self.assertIn("fake/all-zero", res_bad.stderr)

    def test_02_negative_sliding_windows_cover_audio_past_2_seconds(self):
        # Construct 6.0s WAV: silence for first 4.0s, loud tone ONLY in final [4.0s, 6.0s]
        quiet = np.zeros(4 * SAMPLE_RATE, dtype=np.int16)
        loud_tail = _tone(2.0, freq_hz=600.0, amp=18000.0)
        full = np.concatenate([quiet, loud_tail])

        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "tail_speech.wav"
            _write_wav(wav_path, full)

            # Audio chunk windows must include tail window containing the loud 4-6s energy
            chunks = slice_audio_windows(full, window_samples=WINDOW_SAMPLES, stride_samples=16000, min_tail=True)
            self.assertGreaterEqual(len(chunks), 3)
            self.assertGreater(float(np.max(np.abs(chunks[-1]))), 10000.0)

            # Feature window builder must capture high-RMS embeddings from after t=2.0s!
            feat_res = build_feature_windows_from_wavs(
                [wav_path],
                _deterministic_mock_embed_sequence,
                window_frames=WINDOW_FRAMES,
                stride_frames=4,
                silence_onset_per_clip=2,
                seed=42,
            )
            feats = feat_res["features"]
            self.assertEqual(feats.ndim, 3)
            self.assertEqual(feats.shape[1:], (WINDOW_FRAMES, EMBEDDING_DIM))
            self.assertGreater(feat_res["windows_extracted"], 2)
            # First window covers quiet start (~0.05 in col 0), tail window captures loud >0.25 col 0
            self.assertLess(float(np.max(feats[0, :, 0])), 0.1)
            self.assertGreater(float(np.max(feats[:, :, 0])), 0.25)

            # Silence-onset negative clip must place audio after a quiet leading prefix
            rng = np.random.default_rng(7)
            onset_clip = create_silence_onset_clip(loud_tail, rng=rng)
            self.assertEqual(onset_clip.shape, (WINDOW_SAMPLES,))
            self.assertLess(float(np.sqrt(np.mean(onset_clip[:6000].astype(np.float64) ** 2))), 80.0)
            self.assertGreater(float(np.sqrt(np.mean(onset_clip[-6000:].astype(np.float64) ** 2))), 2000.0)

    def test_03_all_required_confusable_phrases_and_split_isolation_guard(self):
        required = {
            "hey jars",
            "hey cars",
            "hey stars",
            "hey there",
            "hey guys",
            "take care",
            "eight hours",
            "high towers",
            "hey",
            "tars",
        }
        phrases = build_confusable_phrase_list()
        self.assertTrue(required.issubset(set(phrases)))
        split_map = resolve_voice_split_map(
            ["en_US-joe-medium", "en_US-kristin-medium", "en_US-norman-medium"],
            train_voices="en_US-joe-medium",
            val_voices="en_US-kristin-medium",
            test_voices="en_US-norman-medium",
        )
        self.assertEqual(split_map["en_US-joe-medium"], "train")
        self.assertEqual(split_map["en_US-kristin-medium"], "validation")
        self.assertEqual(split_map["en_US-norman-medium"], "test")

        # Direct isolation violation check: smuggling test split or ESC-50 must raise ValueError
        test_entry = {
            "id": "t1",
            "path": "test/clip.wav",
            "label": "negative",
            "split": "test",
            "source_id": "librispeech:260",
            "speaker_id": "260",
            "sha256": "abc",
            "license": "CC BY 4.0",
        }
        with self.assertRaises(ValueError):
            assert_experiment_split_isolation([test_entry], [test_entry], forbidden_splits=("test",))

        nc_entry = {
            "id": "e1",
            "path": "train/5-103415-A-2.wav",
            "label": "negative",
            "split": "train",
            "source_id": "esc50:5-103415-A-2.wav",
            "sha256": "def",
            "license": "CC BY-NC 3.0",
        }
        with self.assertRaises(ValueError):
            assert_experiment_split_isolation([nc_entry], [nc_entry])

        # Verify rejected NC/lessac voices remain blocked and new voices carry verified permissive licenses
        for nc_voice in ("en_US-libritts_r-medium", "en_US-lessac-medium", "en_US-hfc_female-medium", "en_US-hfc_male-medium"):
            self.assertIn(nc_voice, REJECTED_VOICES)
            self.assertNotIn(nc_voice, APPROVED_VOICES)
        self.assertGreaterEqual(len(APPROVED_VOICES), 10)

    def test_04_positive_augmentation_variants_and_metadata_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            clean_dir = temp / "piper_clean"
            aug_dir = temp / "piper_augmented"
            wav_p = clean_dir / "positive_piper_en_US-joe-medium_0000.wav"
            _write_wav(wav_p, _tone(0.8, 480.0, amp=3000.0))

            meta_p = clean_dir / "metadata_en_US-joe-medium.csv"
            with open(meta_p, "w", newline="", encoding="utf-8") as handle:
                w = csv.DictWriter(
                    handle,
                    fieldnames=["path", "label", "split", "source_id", "speaker_id", "phrase", "backend", "voice", "rate", "volume", "license", "source_url"],
                )
                w.writeheader()
                w.writerow({
                    "path": wav_p.name,
                    "label": "positive",
                    "split": "train",
                    "source_id": "piper:en_US-joe-medium:clip=0",
                    "speaker_id": "en_US-joe-medium",
                    "phrase": "hey tars",
                    "backend": "piper",
                    "voice": "en_US-joe-medium",
                    "rate": "",
                    "volume": "1.0",
                    "license": "CC0",
                    "source_url": "https://github.com/OHF-Voice/voice-datasets",
                })

            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "augment_positive_samples.py"),
                    "--input-dir",
                    str(clean_dir),
                    "--metadata-csv",
                    str(meta_p),
                    "--output-dir",
                    str(aug_dir),
                    "--variants",
                    "8",
                    "--seed",
                    "1234",
                    "--path-prefix",
                    "piper_augmented",
                ],
                check=True,
                capture_output=True,
            )
            aug_files = sorted(aug_dir.glob("*.wav"))
            self.assertEqual(len(aug_files), 8)
            # Silence-offset / tempo variants produce distinct lengths & remain 16kHz mono
            durations = {wave.open(str(f), "rb").getnframes() for f in aug_files}
            self.assertGreater(len(durations), 1)

            combined_csv = temp / "positive_combined_metadata.csv"
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "merge_positive_metadata.py"),
                    "--clean-dir",
                    str(clean_dir),
                    "--clean-prefix",
                    "piper_clean",
                    "--augmented-metadata",
                    str(aug_dir / "positive_augmented_metadata.csv"),
                    "--output",
                    str(combined_csv),
                ],
                check=True,
                capture_output=True,
            )
            with open(combined_csv, newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 9)
            self.assertTrue(any(r["path"].startswith("piper_clean/") for r in rows))
            self.assertTrue(any(r["path"].startswith("piper_augmented/") for r in rows))

    def test_05_reproducible_batch_generator_coverage_and_train_patching(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            pos_path = temp / "pos.npy"
            neg_path = temp / "neg.npy"
            np.save(pos_path, np.arange(10 * 16 * 96, dtype=np.float32).reshape(10, 16, 96))
            np.save(neg_path, (1000 + np.arange(20 * 16 * 96, dtype=np.float32)).reshape(20, 16, 96))

            gen1 = ShuffledMmapBatchGenerator(
                {"positive": str(pos_path), "adversarial_negative": str(neg_path)},
                n_per_class={"positive": 5, "adversarial_negative": 10},
                label_transform_funcs={"positive": lambda x: [1 for _ in x], "adversarial_negative": lambda x: [0 for _ in x]},
                seed=2026,
            )
            gen2 = ShuffledMmapBatchGenerator(
                {"positive": str(pos_path), "adversarial_negative": str(neg_path)},
                n_per_class={"positive": 5, "adversarial_negative": 10},
                label_transform_funcs={"positive": lambda x: [1 for _ in x], "adversarial_negative": lambda x: [0 for _ in x]},
                seed=2026,
            )
            try:
                batches1 = [next(gen1) for _ in range(2)]
                batches2 = [next(gen2) for _ in range(2)]
                for (x1, y1), (x2, y2) in zip(batches1, batches2):
                    self.assertTrue(np.array_equal(x1, x2))
                    self.assertTrue(np.array_equal(y1, y2))
                cov = gen1.coverage_report()
                self.assertEqual(cov["positive"]["coverage_ratio"], 1.0)
                self.assertEqual(cov["adversarial_negative"]["coverage_ratio"], 1.0)
            finally:
                gen1.close()
                gen2.close()

            # Verify openwakeword/train.py source patching applies cleanly against expected upstream snippets
            sample_train_src = """
def auto_train():
    val_set_hrs = 11.3
    weights = np.linspace(1, max_negative_weight, int(steps)).tolist()
    weights = np.linspace(1, max_negative_weight, int(steps)).tolist()
    weights = np.linspace(1, max_negative_weight, int(steps)).tolist()
    compute_features_from_generator(positive_clips_train_generator, n_total=len(os.listdir(positive_train_output_dir)), clip_duration=32000)
    compute_features_from_generator(negative_clips_train_generator, n_total=len(os.listdir(negative_train_output_dir)), clip_duration=32000)
    compute_features_from_generator(positive_clips_test_generator, n_total=len(os.listdir(positive_test_output_dir)), clip_duration=32000)
    compute_features_from_generator(negative_clips_test_generator, n_total=len(os.listdir(negative_test_output_dir)), clip_duration=32000)
    oww = Model(n_classes=1, input_shape=input_shape, model_type=config["model_type"], layer_dim=32)
        batch_generator = mmap_batch_generator(
            config["feature_data_files"],
            n_per_class=config["batch_n_per_class"],
            data_transform_funcs=data_transforms,
            label_transform_funcs=label_transforms
        )
        X_train = torch.utils.data.DataLoader(IterDataset(batch_generator),
                                              batch_size=None, num_workers=n_cpus, prefetch_factor=16)
        oww.export_model(model=best_model, model_name=config["model_name"], output_dir=config["output_dir"])
    # Convert the model from onnx to tflite format
    convert_onnx_to_tflite(a, b.tflite))
"""
            patched = patch_openwakeword_train_source(sample_train_src, seed=777)
            self.assertIn("ShuffledMmapBatchGenerator(", patched)
            self.assertIn("num_workers=0", patched)
            self.assertIn("n_total=len(positive_clips_train)", patched)
            self.assertIn("_tars_val_set_hrs", patched)
            self.assertIn("set_deterministic_seed(", patched)
            self.assertNotIn("prefetch_factor=16", patched)
            self.assertNotIn("np.linspace(1, max_negative_weight", patched)

            # Seeded determinism check on PyTorch optimization loop if torch installed
            try:
                import torch
            except ImportError:
                return
            w_states = []
            for _ in range(2):
                set_deterministic_seed(123)
                layer = torch.nn.Linear(8, 1)
                opt = torch.optim.Adam(layer.parameters(), lr=1e-3)
                x = torch.randn(4, 8)
                loss = layer(x).pow(2).mean()
                loss.backward()
                opt.step()
                w_states.append(layer.weight.detach().numpy().copy())
            self.assertTrue(np.array_equal(w_states[0], w_states[1]))

    def test_06_evaluation_excludes_gap_duration_and_hard_miner_excludes_test(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            p1 = temp / "n1.wav"
            p2 = temp / "n2.wav"
            _write_wav(p1, _tone(2.0, 300.0))
            _write_wav(p2, _tone(2.0, 320.0))

            class _FakeModel:
                def predict_clip(self, audio, padding=1, chunk_size=1280):
                    # Mirror openWakeWord Model.predict_clip start/end silence padding.
                    total_samples = len(audio) + (2 * SAMPLE_RATE * int(padding) if padding else 0)
                    n_chunks = len(range(0, total_samples - chunk_size, chunk_size))
                    # Trigger at frame 18 (real clip 1) and also simulate an artifact at frame 45 (pure gap silence)
                    # to prove gap silence frames are excluded from real_frame_scores and duration metrics.
                    return [{"m": 0.9 if i in (18, 45) else 0.01} for i in range(n_chunks)]

            with self.assertRaises(ValueError):
                evaluate_negative_stream(_FakeModel(), "m", [p1, p2], gap_seconds=1.0)

            res = evaluate_negative_stream(_FakeModel(), "m", [p1, p2], gap_seconds=2.5)
            # Real audio duration MUST be exact 4.0s (not 4.0s + 2.5s gap + 2.0s padding = 8.5s)
            self.assertAlmostEqual(res["real_audio_duration_seconds"], 4.0, places=3)
            self.assertGreater(res["padded_stream_duration_seconds"], 8.0)

            metrics = compute_threshold_metrics(
                positive_clip_scores=[0.95],
                negative_frame_scores=res["real_frame_scores"],
                real_negative_duration_seconds=res["real_audio_duration_seconds"],
                thresholds=[0.5],
                cooldown_seconds=1.0,
            )
            # 1 event over 4.0 real seconds = 900.0 events/hr
            self.assertEqual(metrics["0.5"]["negative_events"], 1)
            self.assertAlmostEqual(metrics["0.5"]["negative_events_per_hour"], 900.0, places=2)

            # Hard-negative miner must NEVER emit test or validation clips even when speakers/paths appear in analysis
            fp_analysis = {
                "split": "test",
                "top_triggers_overall": [
                    {"source_id": "librispeech:260", "relative_path": "test/260_a.wav", "max_score": 0.8},
                    {"source_id": "librispeech:100", "relative_path": "train/100_a.wav", "max_score": 0.7},
                ],
                "corpora": {},
            }
            manifest = {
                "entries": [
                    {"id": "1", "path": "test/260_a.wav", "split": "test", "source_id": "librispeech:260", "speaker_id": "260"},
                    {"id": "2", "path": "validation/500_a.wav", "split": "validation", "source_id": "librispeech:500", "speaker_id": "500"},
                    {"id": "3", "path": "train/100_a.wav", "split": "train", "source_id": "librispeech:100", "speaker_id": "100"},
                ]
            }
            eligible, audit = mine_train_hard_negatives(fp_analysis, manifest)
            self.assertEqual([e["id"] for e in eligible], ["3"])
            self.assertEqual(audit["excluded_test_clips"], 1)

    def test_07_workflows_do_not_autotrigger_training_on_push(self):
        for wf_name in ("hey-tars-experimental-training.yml", "hey-tars-cpu-smoke.yml"):
            wf_path = ROOT / ".github" / "workflows" / wf_name
            wf_data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
            # YAML `on` key parses as boolean True under PyYAML SafeLoader unless quoted
            triggers = wf_data.get("on", wf_data.get(True, {}))
            self.assertIn("workflow_dispatch", triggers)
            self.assertNotIn("push", triggers)

    def test_08_real_openwakeword_audio_features_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            w_long = temp / "long_neg.wav"
            w_short = temp / "short_neg.wav"
            _write_wav(w_long, _tone(4.0, 380.0))
            _write_wav(w_short, _tone(0.85, 620.0))

            embed_fn = default_openwakeword_embed_sequence()
            win_out = build_feature_windows_from_wavs(
                [w_long, w_short],
                embed_fn,
                stride_frames=8,
                silence_onset_per_clip=1,
            )
            feats = win_out["features"]
            self.assertEqual(feats.ndim, 3)
            self.assertEqual(feats.shape[1:], (WINDOW_FRAMES, EMBEDDING_DIM))
            self.assertGreater(feats.shape[0], 4)
            self.assertTrue(np.isfinite(feats).all())
            self.assertGreater(float(np.std(feats)), 0.0)
            self.assertAlmostEqual(win_out["total_audio_seconds"], 4.85, places=2)

            val_out = build_validation_feature_stream([w_long, w_short], embed_fn, gap_seconds=2.5)
            val_feats = val_out["features"]
            self.assertEqual(val_feats.ndim, 2)
            self.assertEqual(val_feats.shape[1], EMBEDDING_DIM)
            self.assertGreater(val_feats.shape[0], 30)
            self.assertTrue(np.isfinite(val_feats).all())
            self.assertGreater(float(np.std(val_feats)), 0.0)
            self.assertAlmostEqual(val_out["real_audio_seconds"], 4.85, places=2)


if __name__ == "__main__":
    unittest.main()
