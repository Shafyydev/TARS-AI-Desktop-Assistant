# Personalized Hey TARS review

The optional runtime path is off by default. It requires the existing general
production evidence gate and separate, source-bound personalized validation and
test results. A passing assessment allows an interactive human review; it does
not automatically enable wake mode. A missing or invalid bundle, a noninteractive
session, a declined review, or an initialization error uses typed mode instead.
The normal existing modes remain available when no bundle is requested.

The microphone trial and a small household clip test are useful development
evidence, but do not meet the production gate by themselves. Previously used
test recordings cannot become independent evidence merely by scoring them again.
Do not commit recordings, reports, enrollment data, model weights, credentials,
or the private bundle configuration.

## Prepare personalized evidence

Use `collect_personalized_candidate_scores.py` with the fixed runtime model and
training manifest to score only the separate household **validation** sessions.
Use `freeze_personalized_candidate.py` on that report before collecting or
scoring a fresh independent test. The fixed thresholds are phrase 0.10 and
speaker 0.55; the freeze checks the existing 20-clips-per-speaker validation
requirements. Test scoring requires the validation report and frozen file and
checks split, source, session, artifact, and enrollment identity before loading
models. Neither command enables runtime. Keep every report in ignored local
storage. The user is not required to ask their family for additional recordings
as part of ordinary development; missing independent evidence remains missing.

The separate general production gate still requires its own real-human dataset,
held-out negative audio, frozen threshold, test report, and physical microphone
attestation as documented in `datasets/README.md`. Synthetic fixtures and
self-reported attestations cannot prove the authenticity of the underlying data.

## Private bundle

Once all evidence actually exists, create a local JSON file with these keys.
Paths can be absolute or relative to the JSON file. Each value except
`negative_manifests` names one local file, or the speaker model directory.

```json
{
  "phrase_model": "private/model.onnx",
  "training_manifest": "private/enrollment.json",
  "speaker_model_dir": "private/speaker-model",
  "positive_manifest": "private/positive-manifest.json",
  "negative_manifests": ["private/negative-manifest.json"],
  "validation_report": "private/general-validation.json",
  "frozen_config": "private/general-frozen.json",
  "test_report": "private/general-test.json",
  "microphone": "private/physical-microphone.json",
  "personalized_validation": "private/personalized-validation.json",
  "personalized_validation_manifests": ["private/validation-audio-manifest.json"],
  "personalized_frozen": "private/personalized-frozen.json",
  "personalized_test": "private/personalized-test.json",
  "personalized_test_manifests": ["private/test-audio-manifest.json"],
  "personalized_microphone": "private/personalized-microphone.json"
}
```

Start with `python main.py --hey-tars-config <private-bundle.json>`. The program
checks the bundle and, only if it passes, shows the evidence and asks for an
interactive review. After approval it checks the same evidence again while
preparing the models. If wake setup or microphone input fails, it switches to
typed mode instead of accepting ambient speech as commands. Once a wake is
recognized, a 30-second conversation window allows follow-up speakers. Saying
“stop listening”, “go to sleep”, or “end conversation” closes that window.
Dashboard mute also closes it. This integration must be tested on the actual
device and reviewed before claiming that the feature is production-ready.

The personalized microphone attestation is a separate local JSON object with
`status: "pass"`, `evidence_type: "physical_microphone"`, `recorded_at` in UTC,
the exact `device` name, `phrase_threshold`, `speaker_threshold`, and the same
`runtime_binding` object as the personalized score reports. It describes a
reviewed end-to-end test of the same candidate after its threshold was frozen.
It is an attestation, not independently authenticated evidence. The runtime
checks that the current microphone's reported name matches the attested device.
