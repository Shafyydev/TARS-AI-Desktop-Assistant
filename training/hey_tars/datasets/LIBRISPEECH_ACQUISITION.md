# LibriSpeech Test-Clean Negative Audio Acquisition

Baseline commit: `d59184a`

## Source

- Dataset: LibriSpeech test-clean
- Source URL: https://www.openslr.org/12/
- Archive URL: https://www.openslr.org/resources/12/test-clean.tar.gz
- Download date: 2026-11-30
- Archive SHA-256: `39FDE525E59672DC6D1551919B1478F724438A95AA55F874B576BE21967E6C23`
- License: CC BY 4.0
- License URL: https://creativecommons.org/licenses/by/4.0/
- Attribution: Vassil Panayotov, Guoguo Chen, Daniel Povey, and Sanjeev Khudanpur,
  "LibriSpeech: An ASR Corpus Based on Public Domain Audio Books", ICASSP 2015.

## Usage Permission

LibriSpeech test-clean is real recorded speech from public-domain audiobooks. It is
licensed CC BY 4.0 and may be used commercially with attribution.

## Acquired Data

- Source utterances: 2620
- Total duration: 19452.48 seconds (5.403 hours)
- Original format: 16 kHz FLAC
- Converted format: 16 kHz, mono, 16-bit PCM WAV
- Split by speaker ID:
  - train: 1551 clips / 11185.38 s
  - validation: 702 clips / 5332.33 s
  - test: 367 clips / 2934.77 s

## Manifest

- Manifest: `training/hey_tars/datasets/metadata/librispeech_manifest.json`
- Checksums: `training/hey_tars/datasets/metadata/librispeech_manifest.sha256`
- Metadata: `training/hey_tars/datasets/metadata/librispeech_metadata.csv`
- Validation: passed with `--min-test-positives 0`

## Acquisition Procedure

1. Download the archive from the URL above.
2. Verify the archive SHA-256.
3. Extract the archive.
4. Convert every FLAC file to 16 kHz, mono, 16-bit PCM WAV.
5. Assign splits deterministically by speaker ID.
6. Run `acquire_librispeech_negatives.py`, or run `prepare_hey_tars_dataset.py`
   and `validate_hey_tars_dataset.py`.

## Limitations

- This corpus contains speech, not environmental ambience.
- It does not establish a real-world false activation rate by itself.
- It is complementary to, not a replacement for, environmental negative audio.
