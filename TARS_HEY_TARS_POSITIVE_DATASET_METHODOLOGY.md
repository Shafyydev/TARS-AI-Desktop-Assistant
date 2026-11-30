# Hey TARS Positive Dataset Design and Acquisition Readiness

Baseline commits:
- `348160a` — corrected smoke-test baseline
- `7cbf634` — dataset methodology and evaluation tools
- `5d6cd62` — ESC-50 environmental negative acquisition
- `8a8748a` — ESC-50 audit and held-out ONNX compatibility

## Objective

Define a reproducible, legally reviewable strategy for obtaining and validating
positive "Hey TARS" training and evaluation data. This milestone does not train a
production model, tune a production threshold, or integrate a model into TARS.

## Verified Facts

- The corrected smoke test at `348160a` detected the target phrase when evaluated
  with full-utterance streaming inference.
- ESC-50 provides 2,000 real environmental negative clips with a CC BY-NC 3.0
  license.
- No public dataset is known to contain a large, license-clear collection of
  "Hey TARS" recordings.
- Piper TTS is an open-source local TTS engine. Its engine and voice models have
  separate licenses.
- `pyttsx3` is available locally and can generate WAV files without network
  access, but it provides limited speaker diversity.

## Unresolved Assumptions

- Whether synthetic-only TTS training will be sufficient for production recall is
  not yet established.
- Whether a small set of genuine human recordings is needed for calibration is
  not yet established.
- Whether ESC-50's non-commercial license is acceptable for a future commercial
  TARS distribution is unresolved and requires license review.
- Thresholds, debounce, and cooldown values are not production-ready.

## Source and License Audit

### Synthetic TTS Sources

| Source | Type | License / Access | Commercial Suitability | Notes |
| --- | --- | --- | --- | --- |
| Piper TTS engine | Local TTS | GPL-3.0-or-later for engine code | Engine license is separate from voice data | Use engine only as a tool; review redistribution implications |
| Piper voices on commercial-use list | Local TTS voices | CC0, public domain, CC BY, CC BY-SA, Apache 2.0 depending on voice | Suitable only after checking each voice's chain | Prefer rdh-derived CC0 voices or hifi_tts_92-derived CC BY 4.0 voices |
| Piper lessac-derived or NC voices | Local TTS voices | Research-only or non-commercial | Not suitable for commercial TARS distribution | Exclude by default |
| pyttsx3 / Windows SAPI | Local TTS | System voice licenses vary | Development only; not a redistribution source | Useful for smoke tests and local prototyping |
| edge-tts | Online TTS | Microsoft service terms apply | Not primary source; requires network and service terms review | Optional only |

### Genuine Speech and Negative Sources

| Source | Potential Use | License / Access Notes |
| --- | --- | --- |
| LibriSpeech | Speech negatives, speaker diversity reference | Commonly CC BY 4.0; verify current terms |
| Common Voice | Speaker diversity reference | Mixed CC0 / CC BY; verify current terms |
| MUSAN | Speech, music, noise negatives | Commonly CC BY 4.0; verify current terms |
| ESC-50 | Environmental negative corpus | CC BY-NC 3.0; non-commercial restriction |
| UrbanSound8K | Urban environmental negatives | Verify current license before use |
| FSD50K | Environmental negatives | Mixed licenses; verify per-file terms |

No public dataset is currently documented as containing a large, license-clear
collection of "Hey TARS" recordings.

## Recommended Positive Data Strategy

1. Use synthetic TTS as the primary bulk positive source.
2. Use only Piper voices whose entire training chain is commercially permissible.
3. Prefer CC0 voices for the simplest redistribution position.
4. Use CC BY or CC BY-SA voices only with attribution and license review.
5. Exclude lessac-derived and non-commercial voices by default.
6. Optionally collect a small number of consented human recordings for calibration.
7. Do not require hundreds of manual recordings.
8. Combine synthetic positives with ESC-50 and other independently licensed
   negatives only after split isolation is verified.

## Positive Data Requirements

A positive dataset should include variation in:

- speaker or TTS voice
- speaking rate
- pitch
- volume
- pronunciation and phrasing
- microphone and recording condition
- distance and reverberation
- background noise
- clipping and codec artifacts

Split assignment must be by speaker, voice, source recording, or generation
condition. Random clip-level splitting is not sufficient.

## Proposed Counts

These are staged development targets, not universal minimums:

| Stage | Positive clips | Purpose |
| --- | ---: | --- |
| Smoke | 50 | Pipeline validation |
| Development | 1,000 | Model-quality iteration |
| Held-out positive evaluation | 200 | Independent final evaluation |
| Optional human calibration | 3-5 speakers, 10 clips each | Real-world calibration |

Counts should be revised based on measured recall, score separation, and false
activation behavior.

## Reproducible Preparation Pipeline

1. Generate or acquire positive WAV files.
2. Normalize all audio to 16-bit, 16 kHz, mono WAV.
3. Create a metadata CSV with:
   - `path`
   - `label`
   - `split`
   - `source_id`
   - `speaker_id`
   - `phrase`
   - `backend`
   - `voice`
   - `rate`
   - `volume`
   - `notes`
4. Run `prepare_hey_tars_dataset.py`.
5. Run `validate_hey_tars_dataset.py` or `validate_hey_tars_positive_dataset.py`.
6. Verify no duplicate hashes and no source IDs across splits.
7. Evaluate with `evaluate_hey_tars_model.py` using full-utterance streaming
   inference.

## Leakage Detection

The pipeline must reject:

- duplicate audio hashes
- source IDs appearing in more than one split
- held-out audio used for training or threshold selection
- threshold tuning against held-out data

## Evaluation Requirements

Evaluation must report:

- positive clips evaluated
- positive clip score distribution
- negative frame score distribution
- recall at documented thresholds
- precision, recall, and F1
- score histograms or percentile summaries
- distinct false activations per hour
- total negative audio duration
- threshold, debounce, cooldown, and event-merging rules

Thresholds must be selected using training and validation data only. The
held-out test split is used only for final reporting.

## Provided Tooling

- `training/hey_tars/generate_positive_samples.py`
  - Generates synthetic positive clips using local `pyttsx3`.
  - Writes reproducible metadata.
  - Supports deterministic split assignment by source ID.
- `training/hey_tars/validate_hey_tars_positive_dataset.py`
  - Validates positive-only manifests.
- `training/hey_tars/prepare_hey_tars_dataset.py`
  - Validates WAV properties and writes manifests with SHA-256 hashes.
- `training/hey_tars/validate_hey_tars_dataset.py`
  - Checks integrity and split isolation.
- `training/hey_tars/evaluate_hey_tars_model.py`
  - Runs full-utterance ONNX evaluation.

## Verified Test Result

The positive dataset tooling was tested with one locally generated `pyttsx3`
clip. The generated WAV and metadata passed preparation and positive-only
validation.

Command:

```powershell
python -m unittest discover -s tests -p "test_hey_tars_positive_dataset_tools.py"
```

Result: 2 tests passed.

## Limitations

- `pyttsx3` provides only a small number of local voices and is not a complete
  commercial-grade data source.
- Piper voices require individual license verification before use.
- Synthetic TTS positives may not match real user pronunciation, accent, or
  recording conditions.
- No production model training has been performed.
- No production threshold has been selected.
- No TARS integration has been performed.


See also: TARS_HEY_TARS_LICENSING_AUDIT.md and TARS_HEY_TARS_DATASET_READINESS.md.

