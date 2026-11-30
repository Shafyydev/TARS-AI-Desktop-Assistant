# Experimental Training Dataset Audit

Positive manifest: `C:\Users\acer\TARS-AI-Desktop-Assistant\training\hey_tars\datasets\metadata\positive_combined_manifest.json`
Positive entries: 1200
Positive variants: {'augmented': 960, 'clean': 240}
Positive sources: 240
Positive sources across splits: 0

## Negative Manifests

| Manifest | Entries | Duration (s) | Train | Validation | Test |
| --- | ---: | ---: | ---: | ---: | ---: |
| musan_noise_manifest.json | 763 | 18264.00 | 536 | 116 | 111 |
| librispeech_manifest.json | 2620 | 19452.48 | 1551 | 702 | 367 |

## Licenses

Positive:
- Apache-2.0: 240
- CC BY 4.0: 240
- CC0: 480
- Public domain: 240
musan_noise_manifest.json:
- CC BY 4.0 / public domain (dataset card states no commercial-use restrictions): 763
librispeech_manifest.json:
- CC BY 4.0: 2620

## Result

Validation result: passed
