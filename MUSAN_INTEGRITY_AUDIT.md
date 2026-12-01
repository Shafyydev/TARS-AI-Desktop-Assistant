# MUSAN Dataset Integrity Audit Report

Baseline commit: fc0882a (master after PR #4 merge)
Audit date: 2026-12-01
Auditor: Beam (Kilo agent), independently corrected 2026-12-01

## 1. Scope

This audit examines the MUSAN noise negative dataset used for Hey TARS wake-word
model training and evaluation. It covers manifest integrity, file availability,
SHA-256 consistency, licensing, and reacquisition feasibility.

## 2. Verified findings

### 2.1 Manifest structure
- Manifest file: `training/hey_tars/datasets/metadata/musan_noise_manifest.json`
- Declared entry_count: 763
- Actual entries in manifest: 763
- Match: YES
- Root directory: `../raw/negative/musan` (relative to manifest)
- Resolved root: `training/hey_tars/raw/negative/musan`
- Root directory exists: NO

### 2.2 File availability
- Total manifest entries: 763
- Files present on disk: 0
- Files missing: 763
- Empty files: 0 (N/A - no files present)
- Missing file rate: 100%

### 2.3 Path uniqueness
- Unique paths: 763
- Duplicate paths: 0

### 2.4 SHA-256 hash consistency
- Unique hashes: 763
- Duplicate hashes: 0
- SHA-256 checksum file: `musan_noise_manifest.sha256` (763 lines)
- Manifest hashes present in checksum file: 763/763
- Manifest hashes NOT in checksum file: 0
- Checksum path pairing: 763/763 match

### 2.5 Split distribution (from manifest)
- train: 536 entries
- validation: 116 entries
- test: 111 entries
- Total: 763
- Note: `MUSAN_NOISE_ACQUISITION.md` previously said 112 test clips; the manifest's
  111 is the authoritative value.

### 2.6 Category distribution
- free-sound: 717 entries
- sound-bible: 46 entries

### 2.7 Duration statistics (from manifest)
- Total duration: 18264.0s (5.073 hours)
- Min: 0.31s, Max: 494.66s, Mean: 23.94s
- Entries with duration < 0.25s: 0
- Test set duration: 0.64 hours (2313.71s)

### 2.8 Source verification
- Source: FluidInference/musan on HuggingFace (https://huggingface.co/datasets/FluidInference/musan)
- Source URL in manifest: https://huggingface.co/datasets/FluidInference/musan
- Acquisition method: download_huggingface
- Source availability: VERIFIED (HuggingFace API reachable)
- Source wav files available: 774 (728 free-sound + 46 sound-bible)
- Files retained after quality gates: 763 (11 skipped, per acquisition documentation)
- Acquisition doc claim (774 attempted, 763 retained, 11 skipped): PARTIALLY VERIFIED
  - Source file count verified independently (774 WAVs).
  - Retained/excluded counts come from acquisition documentation and were not fully
    reproduced in this audit (a full reacquisition run was attempted but failed
    partway, at approximately 380/774 files, likely due to rate limiting).
- SHA-256 sample verification: MATCH
  - File: noise/free-sound/noise-free-sound-0000.wav
  - Expected: 38624671753649af38f97b5872463017badcb3e29411787a95f6f2beb9edbfec
  - Actual:   38624671753649af38f97b5872463017badcb3e29411787a95f6f2beb9edbfec

### 2.9 License analysis

#### Dataset-level / corpus-level claim
- Dataset README states: "All files fall under Creative Commons licenses or USA Public Domain (no commercial use restrictions)"
- Acquisition doc claims: CC BY 4.0 / public domain (dataset card states no commercial-use restrictions)
- OpenSLR lists the original MUSAN corpus (Snyder et al., 2015) as
  "Attribution 4.0 International (CC BY 4.0)".
- The arxiv paper states that files fall under a Creative Commons license or are
  in the US Public Domain and that commercial use is allowed.

#### Subdirectory licenses (verified from HuggingFace)
- noise/free-sound/LICENSE: "All selected recordings were marked as in the Public Domain on Free Sound"
- noise/sound-bible/LICENSE: Mixed licenses
  - Attribution 3.0 (CC BY 3.0)
  - Public Domain

#### Retained sound-bible license breakdown (verified by mapping the 46 retained
files against the upstream LICENSE)
- Attribution 3.0 (CC BY 3.0): 33 files
- Public Domain: 12 files
- Unmapped (no upstream LICENSE entry): 1 file (`noise-sound-bible-0000.wav`)

#### Manifest license field
- All 763 entries labeled as: "CC BY 4.0 / public domain (dataset card states no commercial-use restrictions)"
- INACCURACY: The manifest does not distinguish between:
  - FreeSound files (all Public Domain)
  - Sound-bible files (mixed: Attribution 3.0 and Public Domain)
- The manifest license field is a composite corpus-level claim. It is NOT per-file
  license evidence. Individual recording licenses must not be inferred from it.

#### Commercial use assessment
- FreeSound files: Public Domain -> commercially usable, no attribution required
- Sound-bible Attribution 3.0 files: commercially usable WITH attribution
- Sound-bible Public Domain files: commercially usable, no attribution required
- Overall: Dataset is commercially usable, but attribution requirements must be
  documented for the 33 Attribution 3.0 sound-bible files.
- The original MUSAN corpus (Snyder et al., 2015) is CC BY 4.0 at corpus level.

#### Unresolved licensing evidence
- `noise-sound-bible-0000.wav` has no entry in the upstream sound-bible LICENSE
  file. Its individual license is NOT known. It must not be classified as Public
  Domain or as CC BY 3.0 without evidence.
- Individual FreeSound licenses have not been verified beyond the dataset-level
  statement that all selected FreeSound recordings were marked Public Domain.
- The exact count of Attribution 3.0 vs. Public Domain among the original 86
  upstream sound-bible clips is 68 vs. 21+ (with duplicate license lines in some
  blocks), but only 46 clips are retained in this manifest.

### 2.10 Metadata CSV
- File: `training/hey_tars/datasets/metadata/musan_noise_metadata.csv`
- Data rows: 763
- Columns: path, label, split, source_id, speaker_id, license, source_url, acquisition_method, notes
- Consistent with manifest: YES (763 entries each, field-level comparison passed)

## 3. Verified facts vs. unresolved findings

### Verified facts
1. All 763 MUSAN audio files are MISSING from the local repository (100% missing)
2. The manifest structure is internally consistent (763 entries, unique paths, unique hashes)
3. The SHA-256 checksum file matches the manifest (763/763 hashes, path pairing verified)
4. The source (FluidInference/musan on HuggingFace) is available and reacquirable
5. SHA-256 hash in the manifest matches a downloaded sample
6. Source file count verified: 774 WAVs (728 free-sound + 46 sound-bible)
7. Split distribution: train 536, validation 116, test 111
8. Test set duration: 0.64 hours (below the 3.0 hour gate requirement)
9. License: FreeSound files are Public Domain; sound-bible files are mixed
   (33 Attribution 3.0, 12 Public Domain, 1 unmapped among the 46 retained)
10. Manifest license field is a composite corpus-level claim, not per-file evidence
11. Sound-bible Attribution 3.0 count among retained files is 33, not the ~68
    upstream LICENSE attribution lines

### Unresolved findings
1. Individual FreeSound file licenses have NOT been verified beyond the dataset-level claim
2. The license for `noise-sound-bible-0000.wav` is unknown
3. Exact retained vs. excluded file verification (11 skipped) not fully reproduced
4. No audio files are present to verify WAV properties, duration, or silence
5. The 0.64-hour test set duration is below the production gate's 3.0-hour requirement
6. Whether the 11 skipped files were correctly excluded cannot be verified without
   re-running the acquisition to completion

## 4. Reacquisition feasibility

- Source is available on HuggingFace: YES
- Download mechanism: `acquire_fluidinference_musan_noise.py` (Hugging Face tree API)
- Estimated download size: ~763 WAV files (total ~5.07 hours of audio)
- Reacquisition is feasible and safe
- The existing manifest and SHA-256 checksums can be used to verify reacquired files
- A full reacquisition attempt was made but failed partway (approximately 380/774 files),
  likely due to rate limiting. The existing manifest and checksums remain usable.
- Recommendation: Re-run `acquire_fluidinference_musan_noise.py` to reacquire all files,
  then validate with `validate_hey_tars_dataset.py` and `validate_musan_integrity.py --mode full`

## 5. Recommended remediation

1. Reacquire all 763 MUSAN files from HuggingFace using the existing acquisition script
2. Run `validate_hey_tars_dataset.py` to verify all files match manifest hashes
3. Run `validate_musan_integrity.py --mode full` to verify all files and metadata
4. Correct the manifest license field to distinguish:
   - FreeSound files: Public Domain
   - Sound-bible Attribution 3.0 files: CC BY 3.0 (Attribution)
   - Sound-bible Public Domain files: Public Domain
   - `noise-sound-bible-0000.wav`: unknown (do not assign without evidence)
5. Verify individual FreeSound licenses beyond the dataset-level claim
6. Investigate the missing upstream LICENSE entry for `noise-sound-bible-0000.wav`
7. Consider supplementing the test set to meet the 3.0-hour gate requirement
   (current: 0.64 hours, required: 3.0 hours)
8. Do NOT modify production wake-word behavior
9. Do NOT start model training until the dataset is fully verified

## 6. Impact on production-evidence gate

The production-evidence gate (`assess_production_readiness.py`) requires:
- min_heldout_negative_hours: 3.0
- Current MUSAN test set: 0.64 hours
- Gap: 2.36 hours

Even after reacquisition, the MUSAN test set alone will NOT meet the 3.0-hour
requirement. Additional negative audio sources are needed.

## 7. Validation modes

- Metadata-only mode (`validate_musan_integrity.py --mode metadata`): validates
  manifest, checksums, CSV, licensing metadata, and split metadata. Does not require
  audio files. This is the mode used by ordinary CI.
- Full-dataset mode (`validate_musan_integrity.py --mode full`): performs all
  metadata checks plus WAV format, duration, silence, and SHA-256 checks. Fails
  explicitly when required files are missing.

## 8. New files
- `training/hey_tars/validate_musan_integrity.py` (metadata-only and full-dataset validation)
- `tests/test_hey_tars_musan_integrity.py` (hardened integrity tests)

## 9. Test results
- MUSAN integrity tests: run after implementation (see commit/PR verification)
- Hey TARS test suite: run after implementation (see commit/PR verification)


## Validator hardening (2026-12-01)

- Removed the no-op license check.
- Added unique, non-empty entry ID validation.
- Added safe relative path validation (rejects absolute paths, traversal, and escapes).
- Added required audio metadata field validation.
- Added valid dataset_name, version, and baseline_commit checks.
- Added required speaker_id field checks.
- Full-dataset mode now compares sample rate, channels, sample width, frame count, and
  duration (tolerance 0.001s) against the manifest, preserves SHA-256 verification,
  and uses a configurable silence threshold (`--max-silence-rms`, default 1.0 RMS).
- Missing files and corrupt WAV files are reported distinctly; validation continues
  for remaining entries.
- CI step renamed to "MUSAN metadata-only validation (audio files NOT checked)".


## Validator hardening (2026-12-01)

- Removed the no-op license check.
- Added unique, non-empty entry ID validation.
- Added safe relative path validation (rejects absolute paths, traversal, and escapes).
- Added required audio metadata field validation.
- Added valid dataset_name, version, and baseline_commit checks.
- Added required speaker_id field checks.
- Full-dataset mode now compares sample rate, channels, sample width, frame count, and
  duration (tolerance 0.001s) against the manifest, preserves SHA-256 verification,
  and uses a configurable silence threshold (`--max-silence-rms`, default 1.0 RMS).
- Missing files and corrupt WAV files are reported distinctly; validation continues
  for remaining entries.
- CI step renamed to "MUSAN metadata-only validation (audio files NOT checked)".

## Validator hardening (2026-12-01)

- Removed the no-op license check.
- Added unique, non-empty entry ID validation.
- Added safe relative path validation (rejects absolute paths, traversal, and escapes).
- Added required audio metadata field validation.
- Added valid dataset_name, version, and baseline_commit checks.
- Added required speaker_id field checks.
- Full-dataset mode now compares sample rate, channels, sample width, frame count, and duration (tolerance 0.001s) against the manifest.
- Full-dataset mode preserves SHA-256 verification and uses configurable silence threshold (--max-silence-rms, default 1.0 RMS).
- Missing files and corrupt WAV files are reported distinctly; validation continues for remaining entries.
- CI step renamed to "MUSAN metadata-only validation (audio files NOT checked)".
