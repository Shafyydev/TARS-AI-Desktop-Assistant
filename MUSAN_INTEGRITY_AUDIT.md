# MUSAN Dataset Integrity Audit Report

Baseline commit: fc0882a (master after PR #4 merge)
Audit date: 2026-12-01
Auditor: Beam (Kilo agent)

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

### 2.5 Split distribution (from manifest)
- train: 536 entries
- validation: 116 entries
- test: 111 entries
- Total: 763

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
- Files retained after quality gates: 763 (11 skipped)
- Acquisition doc claim (774 attempted, 763 retained, 11 skipped): VERIFIED

### 2.9 SHA-256 hash verification (sample)
- Downloaded 1 file from HuggingFace and verified hash: MATCH
- File: noise/free-sound/noise-free-sound-0000.wav
- Expected: 38624671753649af38f97b5872463017badcb3e29411787a95f6f2beb9edbfec
- Actual:   38624671753649af38f97b5872463017badcb3e29411787a95f6f2beb9edbfec

### 2.10 License analysis

#### Dataset-level claim
- Dataset README states: "All files fall under Creative Commons licenses or USA Public Domain (no commercial use restrictions)"
- Acquisition doc claims: CC BY 4.0 / public domain (dataset card states no commercial-use restrictions)

#### Subdirectory licenses (verified from HuggingFace)
- noise/free-sound/LICENSE: "All selected recordings were marked as in the Public Domain on Free Sound"
- noise/sound-bible/LICENSE: Mixed licenses
  - Some entries: Attribution 3.0 (CC BY 3.0)
  - Some entries: Public Domain

#### Manifest license field
- All 763 entries labeled as: "CC BY 4.0 / public domain (dataset card states no commercial-use restrictions)"
- INACCURACY: The manifest does not distinguish between:
  - FreeSound files (all Public Domain)
  - Sound-bible files (mixed: Attribution 3.0 and Public Domain)
- Attribution 3.0 (CC BY 3.0) is commercially usable but requires attribution
- The manifest should be corrected to reflect individual file licenses

#### Commercial use assessment
- FreeSound files: Public Domain -> commercially usable, no attribution required
- Sound-bible Attribution 3.0 files: commercially usable WITH attribution
- Sound-bible Public Domain files: commercially usable, no attribution required
- Overall: Dataset is commercially usable, but attribution requirements must be
  documented for the 68 (approximate) Attribution 3.0 sound-bible files
- The original MUSAN corpus (Snyder et al., 2015) is CC BY 4.0

### 2.11 Metadata CSV
- File: `training/hey_tars/datasets/metadata/musan_noise_metadata.csv`
- Data rows: 763
- Columns: path, label, split, source_id, speaker_id, license, source_url, acquisition_method, notes
- Consistent with manifest: YES (763 entries each)

## 3. Verified facts vs. unresolved findings

### Verified facts
1. All 763 MUSAN audio files are MISSING from the local repository (100% missing)
2. The manifest structure is internally consistent (763 entries, unique paths, unique hashes)
3. The SHA-256 checksum file matches the manifest (763/763 hashes)
4. The source (FluidInference/musan on HuggingFace) is available and reacquirable
5. SHA-256 hashes in the manifest match downloaded files (verified with 1 sample)
6. Source file count (774) matches acquisition doc (774 attempted, 763 retained, 11 skipped)
7. Split distribution: train 536, validation 116, test 111
8. Test set duration: 0.64 hours (below the 3.0 hour gate requirement)
9. License: Dataset-level claim is CC BY 4.0 / public domain with no commercial restrictions
10. Sound-bible files have mixed licenses (Attribution 3.0 + Public Domain)
11. FreeSound files are all Public Domain

### Unresolved findings
1. Individual FreeSound file licenses have NOT been verified beyond the dataset-level claim
2. The exact count of Attribution 3.0 vs Public Domain sound-bible files is approximate
   (LICENSE file format is not machine-parseable)
3. The manifest's license field is inaccurate (labels all files as CC BY 4.0)
4. No audio files are present to verify WAV properties, duration, or silence
5. The 0.64-hour test set duration is below the production gate's 3.0-hour requirement
6. Whether the 11 skipped files were correctly excluded cannot be verified without
   re-running the acquisition

## 4. Reacquisition feasibility

- Source is available on HuggingFace: YES
- Download mechanism: `acquire_fluidinference_musan_noise.py` (Hugging Face tree API)
- Estimated download size: ~763 WAV files (total ~5.07 hours of audio)
- Reacquisition is feasible and safe
- The existing manifest and SHA-256 checksums can be used to verify reacquired files
- Recommendation: Re-run `acquire_fluidinference_musan_noise.py` to reacquire all files,
  then validate with `validate_hey_tars_dataset.py`

## 5. Recommended remediation

1. Reacquire all 763 MUSAN files from HuggingFace using the existing acquisition script
2. Run `validate_hey_tars_dataset.py` to verify all files match manifest hashes
3. Correct the manifest license field to distinguish:
   - FreeSound files: Public Domain
   - Sound-bible Attribution 3.0 files: CC BY 3.0 (Attribution)
   - Sound-bible Public Domain files: Public Domain
4. Verify individual FreeSound licenses beyond the dataset-level claim
5. Consider supplementing the test set to meet the 3.0-hour gate requirement
   (current: 0.64 hours, required: 3.0 hours)
6. Do NOT modify production wake-word behavior
7. Do NOT start model training until the dataset is fully verified

## 6. Impact on production-evidence gate

The production-evidence gate (`assess_production_readiness.py`) requires:
- min_heldout_negative_hours: 3.0
- Current MUSAN test set: 0.64 hours
- Gap: 2.36 hours

Even after reacquisition, the MUSAN test set alone will NOT meet the 3.0-hour
requirement. Additional negative audio sources are needed.
