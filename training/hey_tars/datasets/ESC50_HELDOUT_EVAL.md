# ESC-50 Held-Out Negative Evaluation

Model: `C:\Users\acer\AppData\Local\Temp\kilo\audit_artifact\hey-tars-cpu-smoke-results\output\hey_tars.onnx`
Manifest: `C:\Users\acer\TARS-AI-Desktop-Assistant\training\hey_tars\datasets\metadata\esc50_manifest.json`
Split: `test`
Clips processed: 400
Clips failed: 0
Total duration: 2000.0 s

## Overall Score Summary

| Metric | Clip max | Frame |
| --- | ---: | ---: |
| count | 400 | 34800 |
| min | 0.248641 | 0.000000 |
| max | 0.360537 | 0.360537 |
| mean | 0.279299 | 0.229578 |
| p95 | 0.318337 | 0.266471 |

## Highest Mean Clip-Max Scores by Category

| Category | Clips | Mean clip max | Max clip max |
| --- | ---: | ---: | ---: |
| cow | 8 | 0.307440 | 0.328610 |
| cat | 8 | 0.300219 | 0.327321 |
| sheep | 8 | 0.296842 | 0.341821 |
| brushing_teeth | 8 | 0.296632 | 0.321318 |
| hen | 8 | 0.296207 | 0.354773 |
| pig | 8 | 0.296195 | 0.327178 |
| church_bells | 8 | 0.292821 | 0.360537 |
| crying_baby | 8 | 0.291900 | 0.300217 |
| laughing | 8 | 0.291671 | 0.339949 |
| dog | 8 | 0.289951 | 0.306615 |

## Notes

This report measures score distributions only. It does not select or tune a
threshold, and it does not claim a production false activation rate.
