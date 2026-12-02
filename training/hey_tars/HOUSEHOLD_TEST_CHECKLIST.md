# Household recording and test checklist

Prepared 2026-12-02. Personal experiment; automatic personalized activation is
not enabled. Existing TARS and manual operation remain unchanged.

## When the family is available

1. Brother: record 20 fresh validation clips with `--speaker s002`.
2. Mother: record 20 fresh validation clips with `--speaker s003`.
3. Say Hey TARS once per clip. Listen before saving. Report the actual room,
   distance and microphone. Record one person at a time without overlapping speech.
4. The user's 20 s001_session002 validation clips are already complete. Keep all
   original session001 training recordings unchanged.

From the repository root, open one recording window at a time:

```powershell
python training/hey_tars/record_household_session.py --speaker s002
python training/hey_tars/record_household_session.py --speaker s003
```

The second command is for after the first session is complete. Nothing records
until Record is pressed. Use a fresh session ID if the proposed folder exists.

## After each session is saved

Prepare its own manifest; substitute the actual speaker/session folder:

```powershell
python training/hey_tars/prepare_household_session.py --session-dir training/hey_tars/datasets/raw/personalized_sessions/s002_session002 --training-manifest training/hey_tars/datasets/metadata/positive_human_manifest.json
```

This requires exactly 20 saved WAVs with matching CSV rows and independent
source/session/hash provenance. It never moves recordings into the training set.
Tell Codex the session is finished so these checks can run on the actual files.

## Combined validation and calibration

Use `personalized_evaluation.py score` with the original training manifest and
three repeated `--evaluation-manifest` arguments pointing to the prepared s001,
s002 and s003 validation manifests. Supply the pinned phrase model and cached
speaker model directory from PERSONALIZED_ACTIVATION_PLAN.md. Save reports under
the ignored `training/hey_tars/output/personalized/` directory with new filenames.

Then use `personalized_evaluation.py calibrate --scores <score-report> --output
<new-calibration-report>`. It refuses to choose thresholds without twenty
validation clips from each speaker. A failed search returns no configuration.
Even a passing search creates an experimental independent-test configuration,
not permission to enable automatic activation.

The current old phrase baseline detected only 8/20 s001 clips at the reference
0.5 threshold. Model improvement is still needed; do not change runtime settings
or claim readiness based on the old synthetic results or a smaller threshold.
One fixed local candidate reached 20/20 target detections but triggered on 5/48
negative prefixes. It also remains unapproved; neither result establishes readiness.

## Separate final tests, later

After calibration is frozen, record a fresh sitting using `--split test` and a
new session, twenty clips per speaker. The recorder suggests session003; use a
later ID if that folder already exists. Never relabel validation clips as test.

Prepare those sessions with `prepare_household_session.py --split test` and
repeat `--reserved-manifest` for the validation manifests. Collect their scores
using `personalized_evaluation.py score --split test`, then use
`personalized_evaluation.py test --scores <test-report> --frozen-config
<calibration-report> --output <new-test-report>`. Test scores cannot tune thresholds.

Before any live integration, separately assess continuous background audio,
phrase-only near misses, real microphone behavior, manual activation/fallback,
and unrestricted conversation after a valid target wake-up. Those are not proved
by isolated clip scores. Keep the existing production evidence gate unchanged.
