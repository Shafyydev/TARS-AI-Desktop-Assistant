#!/usr/bin/env python3
"""Diagnose false-positive triggers on a chosen dataset split cleanly."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from openwakeword.model import Model


def read_wav(path: Path):
    import wave

    with wave.open(str(path), "rb") as handle:
        frames = handle.readframes(handle.getnframes())
        return np.frombuffer(frames, dtype=np.int16), handle.getframerate()


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze false-positive triggers.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--negative-manifest", action="append", required=True)
    parser.add_argument("--split", default="test", choices=["train", "validation", "test"])
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--output-json", required=True)
    args = parser.parse_args()

    model = Model(wakeword_models=[str(Path(args.model).resolve())], inference_framework="onnx")
    model_name = list(model.models.keys())[0]

    report = {"threshold": args.threshold, "split": args.split, "corpora": {}}
    all_triggers = []
    for manifest_arg in args.negative_manifest:
        manifest_path = Path(manifest_arg).resolve()
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        audio_root = (manifest_path.parent / Path(str(manifest.get("root_dir", ".")).replace("\\", "/"))).resolve()
        entries = [e for e in manifest.get("entries", []) if e.get("label") == "negative" and e.get("split") == args.split]

        corpus_triggers = []
        clip_scores = []
        for entry in entries:
            rel_path = str(entry["path"]).replace("\\", "/")
            path = audio_root / Path(rel_path)
            if not path.is_file():
                continue
            audio, _ = read_wav(path)
            preds = model.predict_clip(audio, padding=1)
            scores = [float(p.get(model_name, 0.0)) for p in preds]
            clip_max = float(np.max(scores)) if scores else 0.0
            clip_scores.append((str(path), clip_max, entry.get("source_id", ""), rel_path, entry.get("split", "")))
            if clip_max >= args.threshold:
                corpus_triggers.append(
                    {
                        "path": str(path),
                        "relative_path": rel_path,
                        "split": entry.get("split", ""),
                        "max_score": clip_max,
                        "source_id": entry.get("source_id", ""),
                    }
                )

        clip_scores.sort(key=lambda x: x[1], reverse=True)
        report["corpora"][manifest_path.stem] = {
            "entries": len(entries),
            "trigger_count": len(corpus_triggers),
            "top_10_max_scores": [
                {"path": p, "relative_path": rp, "split": sp, "max_score": s, "source_id": sid}
                for p, s, sid, rp, sp in clip_scores[:10]
            ],
            "triggers": corpus_triggers,
        }
        all_triggers.extend(corpus_triggers)

    report["total_triggers"] = len(all_triggers)
    report["top_triggers_overall"] = sorted(all_triggers, key=lambda x: x["max_score"], reverse=True)[:20]

    output_path = Path(args.output_json).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")
    print(f"Analyzed {sum(c['entries'] for c in report['corpora'].values())} {args.split} clips; {len(all_triggers)} triggers at threshold {args.threshold}")


if __name__ == "__main__":
    main()
