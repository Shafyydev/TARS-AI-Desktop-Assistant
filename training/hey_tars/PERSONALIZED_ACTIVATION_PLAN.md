# Personal Hey TARS activation: verified collection workflow

Updated 2026-12-02. Personal household experiment; activation readiness is unproven.

## Intended behavior

Detect the wake phrase, then verify the speaker against s001 enrollment audio.
Only both passing may start a conversation. s002 and s003 saying the same phrase
are rejection examples for speaker verification. After activation, conversation
is open to everyone. Manual activation and existing fallback remain available.
Runtime currently has phrase detection only; no speaker verifier is integrated.

## Existing evidence

30 WAV recordings exist under `datasets/raw/positive/train`: ten each for s001,
s002 and s003, all named session001. All 30 have distinct SHA-256 hashes and pass
the existing positive audio validator. They remain train-only; do not randomly
divide this session across train, validation and test.

The additional s001_session002 collection is complete: 20 distinct validation
clips, three seconds each, under `datasets/raw/personalized_sessions/`. Positive
audio validation and in-progress role validation passed. Hashes, source IDs and
session IDs do not overlap the training batch. Its manifest is stored beside the
recordings. s002/s003 validation and all held-out test sessions are still missing.

The user confirmed permission from all three participants in the Codex chat on
2026-12-02. Metadata records that confirmation as
`participant-permission-confirmed-by-user`; it does not claim a signed consent
document exists. Device, room, distance, and exact phrase variant are unverified.
Speaker identities and the phrase are user-supplied, not inferred from filenames
or independently verified by an acoustic model.

## CSV and manifest contract

`datasets/metadata/positive_human_metadata.csv` has one row per existing WAV.
`path` is relative to `datasets/raw/positive`, using forward slashes, e.g.
`train/positive_human_s001_session001_001.wav`.

- All clips retain `label=positive`: they contain the wake phrase for stage one.
- s001: `target_speaker=true`, `speaker_role=target`.
- s002/s003: `target_speaker=false`, `speaker_role=non_target_same_phrase`.
- `session_id` and `source_id` use speaker-qualified IDs such as `s001_session001`.
- `phrase_variant=Hey TARS` records the user-reported phrase; notes explicitly
  state that the exact variant was not verified.
- `recording_type=human_recording`, `acquisition_method=human_recording`.
- Keep ordinary background and near-miss phrase negatives in separate manifests.

Preparation scans recursively; it does not limit discovery to CSV rows. Review
the input directory before regenerating. CSV matching tries absolute path, then
filename, then input-root-relative path. Use unique filenames and exact relative
paths. A folder named `train` does not assign a split: explicit CSV `split` wins;
otherwise a hash of `source_id` determines it. Never rely on that fallback here.

Preparation computes IDs, audio properties and hashes. It preserves the existing
license/source/acquisition/notes fields and the five optional fields added for
this workflow: recording_type, target_speaker, speaker_role, phrase_variant,
session_id. Other arbitrary CSV columns are not automatically preserved.

## Reproduce validation from the repository root

```powershell
python training/hey_tars/prepare_hey_tars_dataset.py --input-dir training/hey_tars/datasets/raw/positive --metadata-csv training/hey_tars/datasets/metadata/positive_human_metadata.csv --output training/hey_tars/datasets/metadata/positive_human_manifest.json --dataset-name hey_tars_household_session001 --baseline-commit 8e97cd4
python training/hey_tars/validate_hey_tars_positive_dataset.py --manifest training/hey_tars/datasets/metadata/positive_human_manifest.json
python training/hey_tars/validate_personalized_activation_dataset.py --manifest training/hey_tars/datasets/metadata/positive_human_manifest.json --target-speaker s001 --allow-incomplete-splits
```

Omitting `--allow-incomplete-splits` currently fails as expected: both roles lack
validation and test coverage. Collection validation is not a model evaluation.
Generic positive validation accepts all three speakers; it neither verifies
speaker identity nor proves consent. Notes do not control model behavior.

## Next collection and evaluation

Suggested household pilot totals (collection goals, not acceptance evidence):

| Speaker | Train | Validation | Test | Total | Additional clips |
| --- | ---: | ---: | ---: | ---: | ---: |
| s001 | 60 | 20 | 20 | 100 | 70 |
| s002 | 10 | 20 | 20 | 50 | 40 |
| s003 | 10 | 20 | 20 | 50 | 40 |

The s001_session002 validation sitting is already complete. Collect new s002 and
s003 validation sessions of twenty clips each, per the user's updated request. Later test sessions must be recorded
separately and never used for enrollment, training or threshold selection. Do
not move existing session001 clips to fill quotas. Reusing these same speakers
is deliberate for a household experiment; it is not unknown-speaker testing.

The offline ECAPA candidate is now pinned in speaker_model_lock.json after a
local dependency check and review of its upstream model card/license declaration.
This is an experimental choice, not a verified best model for this household.
Enroll using s001 train clips only;
calibrate the phrase and verification thresholds using validation clips only.
Report stage-one recall, final target activation rate, per-speaker false accepts,
sample counts, and background false activations per real audio hour. Test an
unrestricted post-activation conversation and manual activation separately.
Do not fabricate scores or equate zero errors in a small sample with certainty.

Legacy staging/evaluation scripts do not implement two-stage speaker verification;
some experimental positive selection is restricted to `positive_piper_` files.
Passing this manifest to them does not produce personalized-activation evidence.

## Guided validation recorder

Run `python training/hey_tars/record_household_session.py` to open the local
recording window. It starts with s001/session002 and a goal of 20 clips; s002
and s003 each now have a goal of 20. Start each session in a fresh sitting. Enter
the actual room and distance and confirm the current speaker's permission.
Select the correct speaker before recording. Alternatively, launch with
`--speaker s002` for the brother or `--speaker s003` for the mother. Press
Record, wait for the countdown, and say Hey TARS once. Listen before saving;
use Record again to discard an unsaved take and retry. Update conditions when
distance or background changes. Keep all takes natural and avoid overlapping
speech. Selecting a speaker is a user declaration, not voice identification.

Accepted takes are saved as 3-second, 16 kHz mono PCM WAVs with a per-session
metadata.csv under `datasets/raw/personalized_sessions/<speaker>_<session>/`.
This isolated directory is ignored by Git and is outside the existing training
manifest's input root. Existing WAVs are never overwritten. Opening the window
does not open the microphone; pressing Record does. Closing drops any unsaved
buffer after confirmation. Partial saved sessions are retained; a new launch
uses a new session ID rather than silently continuing an old recording sitting.

The recorder rejects silent, clipped or incomplete buffers and requires playback
before saving. These basic checks cannot establish phrase or identity correctness,
speaker-verification accuracy, or microphone calibration. Saved audio and metadata
must be reviewed and prepared as validation-only evidence after collection; do
not regenerate the shared training manifest with just one session's CSV.

For a completed session, prepare its own manifest using that session directory as
`--input-dir`, its metadata.csv as `--metadata-csv`, and a distinct filename under
`datasets/metadata/` as `--output`. Then run positive audio validation. Cross-session
hash and source isolation must be checked before combined model evaluation.

## Offline speaker-check scaffolding

`offline_personalized_verification.py` can audit the current input manifests:

```powershell
python training/hey_tars/offline_personalized_verification.py --training-manifest training/hey_tars/datasets/metadata/positive_human_manifest.json --evaluation-manifest training/hey_tars/datasets/raw/personalized_sessions/s001_session002/manifest.json
```

The audit finds ten s001 train enrollment candidates and twenty s001 validation
clips, reports missing s002/s003 held-out coverage, and explicitly marks that no
model inference or readiness evaluation took place. It validates referenced
audio and rejects SHA-256, source or session overlap between training and
evaluation. Evaluation cannot select the train split.

The reusable functions normalize per-clip embeddings, create a target centroid
only from s001 train entries, and compare cosine similarity only when the supplied
phrase score passes its threshold. Invalid scores, embeddings or dimensions
raise errors. The encoder and phrase scorer are injected callables. The new
offline encoder below implements the speaker side; a reviewed phrase adapter is
still needed for combined evaluation. This module does not load a checkpoint, tune thresholds,
authenticate users, or connect to runtime. Tests use explicitly mocked vectors
and are not evidence about actual household voice accuracy.

SpeechBrain 0.5.14 imports on this machine. The reminder to collect twenty fresh validation
clips each from s002 and s003 is set for 3 December 2026 at 17:00 Asia/Calcutta.

## Pinned offline speaker diagnostic

`offline_speaker_encoder.py` uses the official
[SpeechBrain ECAPA model](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb/tree/0f99f2d0ebe89ac095bcc5903c4dd8f72b367286),
revision `0f99f2d0ebe89ac095bcc5903c4dd8f72b367286`. Its model card declares
Apache-2.0. That declaration does not establish training-data rights, household
accuracy, or production eligibility. The model lock records SHA-256 and size for
the embedding weights and global embedding normalization statistics. The adapter
verifies both before tensor-only loading with `weights_only=True`. It builds the
reviewed architecture from installed SpeechBrain modules without executing remote
Python or HyperPyYAML. No package upgrade is required for the checked local setup.

The pipeline uses 80-bin Fbank, sentence mean normalization, the pinned ECAPA
network, and its pretrained global embedding normalization. Encoder inputs must
be 16 kHz mono PCM16; no hidden resampling, augmentation, or microphone capture
occurs. All voice processing stays local. The first explicit download fetches
approximately 83 MB of public weights; later runs use verified cached files.
Existing checkpoints and reports are never overwritten.

Run from the repository root (the output directory is ignored by Git):

```powershell
python training/hey_tars/diagnose_speaker_validation.py --training-manifest training/hey_tars/datasets/metadata/positive_human_manifest.json --evaluation-manifest training/hey_tars/datasets/raw/personalized_sessions/s001_session002/manifest.json --download-model --output training/hey_tars/output/personalized/speaker_validation_s001_session002_run001.json
```

Omit `--download-model` once weights are present. Use a new output filename for
each run. The command validates input audio, source/session/hash separation and
evaluation uniqueness before loading the model. It enrolls only the ten s001
train clips, scores held-out validation clips, then rechecks scored audio hashes
before saving a report. Repeat `--evaluation-manifest` to include newly prepared
s002/s003 validation sessions when those recordings exist. Keep the resulting
voice-derived reports and model files private in the ignored output directory.

This diagnostic reports cosine distributions and processing times. It never
chooses a threshold, scores test data, invents phrase scores, measures activation
rates, or updates the running assistant. Missing s002/s003 validation is explicit;
`phrase_model_inference_performed`, `two_stage_evaluation_performed`,
`threshold_selection_performed` and `activation_readiness_established` remain
false. Actual wake-phrase inference, rejection calibration, separate held-out
test sessions and post-activation/manual-fallback acceptance are still needed.

The new adapter/diagnostic tests use synthetic buffers and mocked embeddings.
They verify software contracts only. Actual local diagnostic results are recorded
separately in TARS_MASTER_CONTEXT.md after a successful real-model run.

## Production boundary

Production evidence requirements remain separate and unchanged. Three household
speakers do not satisfy a general multi-speaker production evidence requirement.
`assess_production_readiness.py` exists in the current publication checkout;
its authoritative implementation came from origin/master. Older local branches
may not contain it. This offline diagnostic does not run or
change that gate and cannot substitute for its required evidence. No wake-word
runtime integration or model training is performed by this step. Raw audio remains
ignored by Git, and manual activation/fallback remain unchanged.
