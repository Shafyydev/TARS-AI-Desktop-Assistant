# Hey TARS Dataset Readiness Criteria

Baseline commit: `8d3bdd4`

This document defines readiness gates for the positive dataset pipeline. It does
not authorize production training or TARS integration.

## Readiness Gates

| Gate | Requirement | Status |
| --- | --- | --- |
| Manifest integrity | All files exist, parse as WAV, and have matching SHA-256 hashes | Implemented |
| Audio format | 16-bit, 16 kHz, mono WAV | Implemented |
| Minimum duration | At least 0.25 seconds | Implemented |
| Silence rejection | RMS below threshold rejected | Implemented |
| Metadata completeness | Required provenance fields present | Implemented |
| Split isolation | No duplicate hash or source ID across splits | Implemented |
| Positive-only validation | All entries labeled positive with source and speaker IDs | Implemented |
| License provenance | License field required for positive validation | Implemented |
| Real-world negative corpus | ESC-50 acquired and audited | Implemented |
| Commercial licensing | Individual voice and corpus licenses verified | Partial |
| Speaker/voice diversity | Multiple distinct voices or speakers | Not yet demonstrated |
| Pronunciation diversity | Multiple phrase variants and prosody settings | Not yet demonstrated |
| Recording-condition diversity | Noise, distance, reverberation, and gain variation | Not yet demonstrated |
| Held-out positive evaluation | Independent positive test split available | Not yet demonstrated |

## Proposed Readiness Targets

These are staged targets, not universal production standards:

- At least 3 distinct TTS voices or human speakers.
- At least 3 speaking rates or prosody settings.
- At least 2 phrase variants, such as "hey tars" and "hey, tars".
- At least 100 positive clips for development.
- At least 30 held-out positive clips from unseen voices or conditions.
- At least 2 independent negative sources.
- Complete provenance for every sample.

Counts should be adjusted based on observed score separation and false activation
behavior.

## Validation Commands

```powershell
python -m unittest discover -s tests -p "test_hey_tars_dataset_tools.py"
python -m unittest discover -s tests -p "test_hey_tars_positive_dataset_tools.py"
```

## Current Limitations

- The pipeline has only been tested with one or two local SAPI-generated clips.
- pyttsx3 voices are not commercially verified.
- Piper voices require individual license verification before use.
- No production model has been trained.
- No production threshold has been selected.
- No real-world false activation rate has been established.
