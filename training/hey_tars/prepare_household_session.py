#!/usr/bin/env python3
"""Finalize a saved 20-clip validation/test session without changing audio/CSV."""
import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import tempfile

from offline_personalized_verification import load_collection, select_inputs
from personalized_evaluation import write_new
from prepare_hey_tars_dataset import build_entry, load_metadata
from record_household_session import FIELDS, SPEAKERS


def prepare_session(directory, training_manifest, baseline_commit, output_name="manifest.ready.json", *, split="validation", reserved_manifests=()):
    if split not in {"validation", "test"}:
        raise ValueError("Only explicit validation or test sessions can be prepared.")
    directory = Path(directory).resolve()
    if Path(output_name).name != output_name or not output_name.endswith(".json"):
        raise ValueError("Output must be a JSON filename within the session directory.")
    destination = directory / output_name
    checksum = destination.with_suffix(".sha256")
    if destination.exists() or checksum.exists():
        raise FileExistsError("Existing session evidence is preserved; use a new output filename.")
    csv_path = directory / "metadata.csv"
    with csv_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != FIELDS:
            raise ValueError("Unexpected recorder metadata schema.")
        rows = list(reader)
    speakers = {row["speaker_id"] for row in rows}
    sessions = {row["session_id"] for row in rows}
    if len(speakers) != 1 or not speakers <= set(SPEAKERS) or len(sessions) != 1:
        raise ValueError("Expected one declared household speaker and one session.")
    speaker, session = next(iter(speakers)), next(iter(sessions))
    if not re.fullmatch(speaker + r"_session\d{3,}", session) or directory.name != session:
        raise ValueError("Session folder and declared speaker/session must agree.")
    if len(rows) != SPEAKERS[speaker] or session == f"{speaker}_session001":
        raise ValueError("Need a complete fresh 20-clip session; session001 is reserved for train.")
    filenames = [row["path"] for row in rows]
    if (len(set(filenames)) != len(rows) or any(Path(name).name != name for name in filenames)
            or any(row["split"] != split or row["source_id"] != session for row in rows)):
        raise ValueError("Duplicate/path-escaping clips or inconsistent validation provenance.")
    actual = {str(path.relative_to(directory)) for path in directory.rglob("*.wav")}
    if actual != set(filenames):
        raise ValueError("Saved WAVs and metadata do not match exactly.")
    metadata = load_metadata(csv_path)
    entries = [build_entry(directory / name, directory, metadata) for name in sorted(filenames)]
    if len({entry["sha256"] for entry in entries}) != len(entries):
        raise ValueError("Duplicate audio buffers in the session.")
    manifest = {"root_dir": ".", "dataset_name": f"hey_tars_{session}_{split}",
                "version": "0.1.0", "baseline_commit": baseline_commit,
                "created_at_utc": datetime.now(timezone.utc).isoformat(),
                "entry_count": len(entries), "entries": entries}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, suffix=".json", mode="w", encoding="utf-8", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(manifest, handle)
        training, validation = load_collection(training_manifest), load_collection(temporary)
        reserved = [entry for manifest in reserved_manifests for entry in load_collection(manifest)]
        select_inputs(training + reserved, validation, split)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    write_new(destination, manifest)
    with checksum.open("x", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(f"{entry['sha256']}  {entry['path']}\n")
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session-dir", required=True, type=Path)
    parser.add_argument("--training-manifest", required=True, type=Path)
    parser.add_argument("--output-name", default="manifest.ready.json")
    parser.add_argument("--split", choices=["validation", "test"], default="validation")
    parser.add_argument("--reserved-manifest", type=Path, action="append", default=[], help="Repeat for earlier validation manifests to forbid overlap when preparing test sessions.")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    commit = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    path = prepare_session(args.session_dir, args.training_manifest, commit, args.output_name,
                           split=args.split, reserved_manifests=args.reserved_manifest)
    print(f"Prepared and validated {path}; audio and CSV were preserved. This is collection validation, not model readiness.")


if __name__ == "__main__":
    main()
