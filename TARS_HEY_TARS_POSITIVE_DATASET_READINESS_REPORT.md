# Hey TARS Positive Dataset Readiness Report

Baseline commit: `f7f9d51`

## Dataset Summary

- Clean positive clips: 240
- Augmented positive variants: 960
- Total positive entries: 1200
- Total positive duration: 1331.293 seconds (0.370 hours)
- Clean duration: approximately 266.258 seconds
- Augmented duration: approximately 1065.035 seconds

## Voice Distribution

All voice counts include clean clips and their four augmented variants.

| Voice | Entries |
| --- | ---: |
| en_US-hifi_tts_92-medium | 240 |
| en_US-joe-medium | 240 |
| en_US-kristin-medium | 240 |
| en_US-mike-medium | 240 |
| en_US-sam-medium | 240 |

## Split Distribution

| Split | Entries | Duration (s) |
| --- | ---: | ---: |
| train | 845 | 920.056 |
| validation | 145 | 166.202 |
| test | 210 | 245.035 |

## Variant Distribution

| Variant type | Entries |
| --- | ---: |
| clean | 240 |
| augmented | 960 |

Augmented clips are derived variants of clean clips. They are not independent
recordings and are not counted as independent positive samples.

## Validation Results

Standard validation passed:

```text
Split counts:
  positive: {'train': 845, 'validation': 145, 'test': 210}
Dataset manifest validation passed.
Positive dataset manifest validation passed.
```

Tests passed:

```text
python -m unittest discover -s tests -p "test_hey_tars_dataset_tools.py"
Ran 4 tests ... OK

python -m unittest discover -s tests -p "test_hey_tars_positive_dataset_tools.py"
Ran 2 tests ... OK
```

The optional coarse near-duplicate check was also run. It reported many
fingerprints shared by augmented variants and by distinct clean clips with similar
RMS envelopes. This check is overly sensitive and is not treated as a failure.
It is optional and disabled by default.

## Licensing Status

- Piper voices used: `en_US-joe-medium`, `en_US-mike-medium`,
  `en_US-sam-medium`, `en_US-hifi_tts_92-medium`, and `en_US-kristin-medium`.
- License metadata is present for every generated sample.
- Individual commercial-use verification remains incomplete.
- `pyttsx3` / Windows SAPI voices remain unverified.
- ESC-50 remains isolated from the commercial path.

## Known Limitations

- All positive audio is synthetic TTS.
- Augmented clips are derived variants, not independent recordings.
- No genuine human calibration recordings have been added yet.
- No production model has been trained.
- No production threshold has been selected.
- No TARS integration has been performed.
- No real-world false activation rate has been established.
