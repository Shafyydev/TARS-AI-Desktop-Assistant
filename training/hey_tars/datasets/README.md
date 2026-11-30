# Hey TARS Dataset Layout

This directory defines the reproducible dataset structure for wake-word training and
evaluation. It does not contain audio. Large audio files are intentionally not committed.

## Splits

- `raw/positive/train`: positive training audio.
- `raw/positive/validation`: positive validation audio.
- `raw/positive/test`: independent held-out positive audio.
- `raw/negative/train`: negative training audio.
- `raw/negative/validation`: negative validation audio.
- `raw/negative/test`: independent held-out environmental negative audio.

## Rules

1. No audio file may appear in more than one split.
2. Splits must be separated by source, speaker, session, or recording condition where possible.
3. Held-out test audio must not be used for training, augmentation, threshold selection, or model selection.
4. Every evaluated file must be represented in a manifest with a SHA-256 hash and duration.
5. Synthetic audio may be used for smoke testing, but it must not be reported as real-world environmental audio.
