# MUSAN Noise Acquisition

Baseline commit: `4fba09b`

## Source

- Dataset: FluidInference/musan, noise subset
- Source URL: https://huggingface.co/datasets/FluidInference/musan
- License evidence: Dataset README states that all files fall under Creative Commons licenses or USA public domain, with no commercial-use restrictions.
- Download date: 2026-11-30
- Acquisition method: Hugging Face dataset tree API, one file per request

## Acquired Data

- Source files attempted: 774
- Valid files retained: 763
- Files skipped by quality gates: 11
- Total duration: 18264.0 seconds (5.073 hours)
- Split counts:
  - train: 536 clips / 12924.66 s
  - validation: 116 clips / 3025.63 s
  - test: 112 clips / 2313.71 s
- Categories:
  - free-sound: 717 clips
  - sound-bible: 46 clips

## Manifest

- Manifest: `training/hey_tars/datasets/metadata/musan_noise_manifest.json`
- Checksums: `training/hey_tars/datasets/metadata/musan_noise_manifest.sha256`
- Metadata: `training/hey_tars/datasets/metadata/musan_noise_metadata.csv`
- Validation: passed with `--min-test-positives 0`

## Acquisition Procedure

1. List files from the Hugging Face dataset tree under `noise/`.
2. Download each WAV file.
3. Validate 16-bit, 16 kHz, mono WAV format.
4. Reject clips shorter than 0.25 seconds or with RMS below 1.0.
5. Assign deterministic splits by source path.
6. Run `prepare_hey_tars_dataset.py`.
7. Run `validate_hey_tars_dataset.py`.

## Licensing Notes

- The dataset card states that all files fall under Creative Commons licenses or
  USA public domain and have no commercial-use restrictions.
- Individual FreeSound recordings may have their own attribution requirements.
- This repository does not claim to have verified every individual upstream
  FreeSound license beyond the dataset-level statement.
- ESC-50 remains isolated from the commercial path because it is CC BY-NC 3.0.

## Limitations

- This is a noise subset, not a full environmental corpus.
- It does not include music, television, traffic-specific, or household-appliance
  categories beyond those present in the source files.
- It does not establish a production false activation rate.
- No model training or threshold tuning was performed.
