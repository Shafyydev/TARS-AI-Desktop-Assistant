#!/usr/bin/env python3
"""Create an independently validated MUSAN view, preserving original data."""
import argparse
import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile

from offline_speaker_encoder import download_artifact, verify_artifact
from personalized_evaluation import write_new
from validate_hey_tars_dataset import sha256_file, validate_manifest


def repair_lock():
    return json.loads(Path(__file__).with_name("musan_repair_lock.json").read_text(encoding="utf-8"))


def prepare_view(original_manifest, output_directory, allow_download=False):
    original_manifest = Path(original_manifest).resolve()
    output = Path(output_directory).resolve()
    if output.exists():
        raise FileExistsError("Use a fresh output directory; originals and earlier repairs are preserved.")
    original_hash = sha256_file(original_manifest)
    source = json.loads(original_manifest.read_text(encoding="utf-8"))
    original_root = (original_manifest.parent / source["root_dir"]).resolve()
    lock = repair_lock()
    indexed = {entry["path"]: entry for entry in source["entries"]}
    if not set(lock["files"]) <= set(indexed) or any(e["label"] != "negative" for e in source["entries"]):
        raise ValueError("This lock does not match the declared MUSAN negative collection.")
    original_repair_hashes = {}
    for name in lock["files"]:
        path = (original_root / name).resolve()
        path.relative_to(original_root)
        original_repair_hashes[name] = sha256_file(path)
        if original_repair_hashes[name] != indexed[name]["sha256"]:
            raise ValueError("Original data changed relative to its manifest; review before preparing copies.")
    if not allow_download:
        raise ValueError("Explicit --download-repairs is required; no source files were changed.")
    output.mkdir(parents=True)
    replacements = {}
    for name, expected in lock["files"].items():
        destination = output / "replacements" / name
        destination.resolve().relative_to(output)
        url = f"https://huggingface.co/datasets/{lock['repository']}/resolve/{lock['revision']}/{name}"
        download_artifact(url, destination, expected)
        verify_artifact(destination, expected)
        replacements[name] = destination
    common_root = Path(os.path.commonpath([original_root, output]))
    manifest = copy.deepcopy(source)
    manifest["root_dir"] = os.path.relpath(common_root, output)
    manifest["dataset_name"] = source["dataset_name"] + "_source_verified_repair_view"
    manifest["created_at_utc"] = datetime.now(timezone.utc).isoformat()
    manifest["original_manifest_sha256"] = original_hash
    manifest["repair_source"] = lock
    for entry in manifest["entries"]:
        name = entry["path"]
        target = replacements.get(name, original_root / name)
        entry["path"] = Path(os.path.relpath(target, common_root)).as_posix()
        if name in replacements:
            entry["sha256"] = lock["files"][name]["sha256"]
            entry["notes"] = str(entry.get("notes") or "") + "; separate source-verified repair copy; original preserved"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=output, suffix=".json", mode="w", encoding="utf-8", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(manifest, handle)
        errors, counts = validate_manifest(temporary, min_test_positives=0, min_test_negatives=0, require_license=True)
        if errors:
            raise ValueError("Corrected view is not valid: " + "; ".join(errors[:8]))
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    if sha256_file(original_manifest) != original_hash or any(sha256_file(original_root / name) != digest for name, digest in original_repair_hashes.items()):
        raise ValueError("Original manifest/audio changed while preparing the view.")
    destination = output / "manifest.json"
    write_new(destination, manifest)
    with destination.with_suffix(".sha256").open("x", encoding="utf-8") as handle:
        for entry in manifest["entries"]:
            handle.write(f"{entry['sha256']}  {entry['path']}\n")
    write_new(output / "repair_report.json", {"report_type": "source_verified_musan_repair_view",
              "original_manifest_sha256": original_hash, "original_repaired_file_hashes": original_repair_hashes,
              "replacements": lock["files"], "validated_entries": len(manifest["entries"]), "split_counts": counts,
              "original_files_preserved": True, "production_readiness_established": False})
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-manifest", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--download-repairs", action="store_true")
    args = parser.parse_args()
    destination = prepare_view(args.original_manifest, args.output_dir, args.download_repairs)
    print(f"Verified corrected view: {destination}. Original files/metadata preserved; not model readiness.")


if __name__ == "__main__":
    main()
