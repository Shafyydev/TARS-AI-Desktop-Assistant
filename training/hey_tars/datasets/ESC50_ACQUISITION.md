# ESC-50 Environmental Audio Acquisition

Baseline commit: `7cbf634`

## Source

- Dataset: ESC-50: Dataset for Environmental Sound Classification
- Source URL: https://github.com/karolpiczak/ESC-50
- Archive URL: https://codeload.github.com/karolpiczak/ESC-50/zip/refs/heads/master
- Download date: 2026-11-30
- Archive SHA-256: `805AFC618AFF80EFF0641D51311647871FEAD5807DA68BB18E43A27DB47A79CE`
- License: Creative Commons Attribution-NonCommercial 3.0 Unported (CC BY-NC 3.0)
- License URL: https://creativecommons.org/licenses/by-nc/3.0/
- Attribution: Karol J. Piczak, "ESC: Dataset for Environmental Sound Classification", Proceedings of the 23rd ACM International Conference on Multimedia, 2015.

## Usage Permission

ESC-50 is real recorded environmental audio. Its license is CC BY-NC 3.0. It may be
used for non-commercial research and development. Commercial use, redistribution,
or incorporation into a commercial product requires separate permission. This
repository does not claim commercial rights to ESC-50.

## Acquired Data

- Source clips: 2000
- Clip duration: 5.0 seconds each
- Total duration: 10000.0 seconds (2.777... hours)
- Original format: 44.1 kHz, mono, 16-bit WAV
- Converted format: 16 kHz, mono, 16-bit PCM WAV
- Categories: 50
- Duration per category: 200.0 seconds

## Split Assignment

ESC-50 folds were used as the split boundary:

| Split | ESC-50 folds | Clips | Duration |
| --- | --- | ---: | ---: |
| train | 1, 2, 3 | 1200 | 6000.0 s |
| validation | 4 | 400 | 2000.0 s |
| test | 5 | 400 | 2000.0 s |

Each ESC-50 clip has a unique `source_id` (`filename`), so no source recording
appears in more than one split.

## Manifest

- Manifest: `training/hey_tars/datasets/metadata/esc50_manifest.json`
- Checksums: `training/hey_tars/datasets/metadata/esc50_manifest.sha256`
- Metadata: `training/hey_tars/datasets/metadata/esc50_metadata.csv`
- Validation: passed with `--min-test-positives 0`

## Acquisition Procedure

1. Download the archive from the URL above.
2. Verify the archive SHA-256.
3. Extract the archive.
4. Convert every file in `audio/` to 16 kHz, mono, 16-bit PCM WAV.
5. Place converted files under `training/hey_tars/datasets/raw/negative/esc50/<split>/`.
6. Generate `esc50_metadata.csv` with columns `path,label,split,source_id,notes`.
7. Run `prepare_hey_tars_dataset.py`.
8. Run `validate_hey_tars_dataset.py`.

## Limitations

- ESC-50 is non-commercial licensed audio.
- ESC-50 clips are short (5 seconds) and categorized, not continuous long-form environmental recordings.
- The acquired corpus contains no positive "Hey TARS" recordings.
- No model evaluation has been run on this corpus yet.
- This corpus is independent from the synthetic smoke-test audio, but it is not by
  itself sufficient to establish a production false activation rate.
