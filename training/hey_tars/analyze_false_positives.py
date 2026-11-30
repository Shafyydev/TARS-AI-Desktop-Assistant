#!/usr/bin/env python3
"""Diagnose false-positive triggers for an experimental wake-word model."""

import argparse
import json
from pathlib import Path

import numpy as np
from openwakeword.model import Model


def read_wav(path):
    import wave

    with wave.open(str(path), "rb") as handle:
        frames = handle.readframes(handle.getnframes())
        return np.frombuffer(frames, dtype=np.int16), handle.getframerate()


def main():
    parser = argparse.ArgumentParser(description="Analyze false-positive triggers.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--negative-manifest", action="append", required=True)
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--output-json", required=True)
    args = parser.parse_args()

    model = Model(wakeword_models=[str(Path(args.model).resolve())], inference_framework="onnx")
    model_name = list(model.models.keys())[0]

    report = {"threshold": args.threshold, "corpora": {}}
    all_triggers = []
    for manifest_arg in args.negative_manifest:
        manifest_path = Path(manifest_arg).resolve()
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        audio_root = (manifest_path.parent / Path(manifest.get("root_dir", "."))).resolve()
        entries = [e for e in manifest.get("entries", []) if e.get("label") == "negative" and e.get("split") == "test"]

        corpus_triggers = []
        clip_scores = []
        for entry in entries:
            path = audio_root / Path(entry["path"])
            if not path.is_file():
                continue
            audio, sr = read_wav(path)
            preds = model.predict_clip(audio, padding=1)
            scores = [float(p.get(model_name, 0.0)) for p in preds]
            clip_max = float(np.max(scores)) if scores else 0.0
            clip_scores.append((str(path), clip_max, entry.get("source_id", "")))
            if clip_max >= args.threshold:
                corpus_triggers.append({"path": str(path), "max_score": clip_max, "source_id": entry.get("source_id", "")})

        clip_scores.sort(key=lambda x: x[1], reverse=True)
        report["corpora"][manifest_path.stem] = {
            "entries": len(entries),
            "trigger_count": len(corpus_triggers),
            "top_10_max_scores": [{"path": p, "max_score": s, "source_id": sid} for p, s, sid in clip_scores[:10]],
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
    print(f"Analyzed {sum(c['entries'] for c in report['corpora'].values())} clips; {len(all_triggers)} triggers at threshold {args.threshold}")
    for name, info in report["corpora"].items():
        print(f"  {name}: {info['trigger_count']} triggers / {info['entries']} clips")
    if all_triggers:
        print("Top triggers:")
        for t in report["top_triggers_overall"][:10]:
            print(f"  {t['max_score']:.4f}  {t['path']}")


if __name__ == "__main__":
    main()
