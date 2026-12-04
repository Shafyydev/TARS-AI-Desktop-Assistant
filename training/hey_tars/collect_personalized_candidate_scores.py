#!/usr/bin/env python3
"""Collect bound offline scores for the exact two-centroid candidate.

Never opens a microphone or enables TARS. Reports contain private scores and must
remain local. Test scoring requires a threshold frozen on separate validation.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core.personalized_wake_readiness import runtime_binding
from experimental_speaker_candidate import build_centroids, score_candidate
from offline_personalized_verification import load_collection, select_inputs
from offline_phrase_scorer import OfflinePhraseScorer
from offline_speaker_encoder import OfflineSpeakerEncoder
from personalized_evaluation import calibrate, fingerprint, identity, write_new
from validate_hey_tars_dataset import sha256_file


def check_test_preflight(training, evaluation, validation_report, frozen, binding):
    """Reject changed recipes and overlap before initializing or scoring models."""
    if not training or any(e.get('split') != 'train' for e in training):
        raise ValueError('Only training enrollment is allowed.')
    if not evaluation or any(e.get('split') != 'test' for e in evaluation):
        raise ValueError('Only separate test clips are allowed.')
    expected = calibrate(validation_report, minimum=20, phrase_grid=(.1,), speaker_grid=(.55,))
    if expected.get('status') != 'frozen_for_independent_test_only':
        raise ValueError('Validation did not meet the personalized targets.')
    if {k: v for k, v in frozen.items() if k != 'frozen_at_utc'} != expected:
        raise ValueError('Frozen threshold or validation evidence differs.')
    if validation_report.get('models') != {'runtime_binding': binding}:
        raise ValueError('Runtime artifacts differ from validation.')
    if (validation_report.get('scoring_recipe') != 'fixed_two_centroid_candidate_v1'
            or validation_report.get('collector_sha256') != binding['code_sha256']['candidate_collector']):
        raise ValueError('Validation scores do not use the bound candidate collector.')
    if (expected['training_fingerprint'] != binding['training_fingerprint']
            or expected['enrollment_fingerprint'] != binding['enrollment_fingerprint']):
        raise ValueError('Enrollment changed after validation.')
    try:
        timestamp = datetime.fromisoformat(frozen['frozen_at_utc'].replace('Z', '+00:00'))
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ValueError('Invalid frozen time.') from exc
    if timestamp.tzinfo is None or timestamp > datetime.now(timezone.utc):
        raise ValueError('Frozen time is missing or in the future.')
    try:
        validation_end = datetime.fromisoformat(validation_report['completed_at_utc'].replace('Z', '+00:00'))
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ValueError('Invalid validation completion time.') from exc
    if validation_end.tzinfo is None or validation_end > timestamp:
        raise ValueError('Validation must finish before the threshold is frozen.')
    for field in ('sha256', 'source_id', 'session_id'):
        if {e[field] for e in evaluation} & {e[field] for e in expected['reserved_evidence']}:
            raise ValueError(f'Test input overlaps previously used evidence by {field}.')
    select_inputs(training, evaluation, 'test')


def collect_candidate_scores(training, evaluation, phrase_scorer, encoder, binding, *, split,
                             validation_report=None, frozen=None):
    """Score the fixed candidate; test data requires pre-existing frozen evidence."""
    started = datetime.now(timezone.utc).isoformat()
    if split not in ('validation', 'test'):
        raise ValueError('Only validation and test scoring are supported.')
    if split == 'test':
        if not isinstance(validation_report, dict) or not isinstance(frozen, dict):
            raise ValueError('Test scoring requires frozen validation evidence.')
        check_test_preflight(training, evaluation, validation_report, frozen, binding)
    if any(entry.get('split') != 'train' for entry in training):
        raise ValueError('Enrollment input must contain only training clips.')
    if any(entry.get('split') != split for entry in evaluation):
        raise ValueError('Evaluation input contains a different split.')
    enrollment, heldout = select_inputs(training, evaluation, split)
    if (fingerprint([identity(e) for e in training]) != binding['training_fingerprint']
            or fingerprint([identity(e) for e in enrollment]) != binding['enrollment_fingerprint']):
        raise ValueError('Enrollment does not match the bound runtime.')
    if hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != binding['code_sha256']['candidate_collector']:
        raise ValueError('Candidate collector differs from the bound runtime.')
    centroids = build_centroids(enrollment, encoder)
    rows = []
    for entry in heldout:
        if sha256_file(entry['audio_path']) != entry['sha256']:
            raise ValueError('Evaluation audio hash mismatch.')
        phrase = float(phrase_scorer(entry['audio_path']))
        if not 0 <= phrase <= 1:
            raise ValueError('Invalid phrase score.')
        speaker = score_candidate(entry['audio_path'], entry['sha256'], centroids, encoder)
        rows.append({**identity(entry), 'phrase_score': phrase, 'speaker_score': speaker})
    for entry in training + heldout:
        if sha256_file(entry['audio_path']) != entry['sha256']:
            raise ValueError('Audio changed during inference.')
    completed = datetime.now(timezone.utc).isoformat()
    return {'report_type': 'personalized_clip_scores_v1', 'split': split,
            'started_at_utc': started, 'completed_at_utc': completed, 'created_at_utc': completed,
            'scoring_recipe': 'fixed_two_centroid_candidate_v1',
            'collector_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'models': {'runtime_binding': binding}, 'enrollment': [identity(e) for e in enrollment],
            'training_evidence': [identity(e) for e in training], 'scores': rows,
            'phrase_model_inference_performed': True, 'speaker_model_inference_performed': True,
            'threshold_selection_performed': False, 'runtime_enable_allowed': False,
            'activation_readiness_established': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--training-manifest', required=True, type=Path)
    parser.add_argument('--evaluation-manifest', action='append', required=True, type=Path)
    parser.add_argument('--split', required=True, choices=('validation', 'test'))
    parser.add_argument('--phrase-model', required=True, type=Path)
    parser.add_argument('--speaker-model-dir', required=True, type=Path)
    parser.add_argument('--validation-report', type=Path)
    parser.add_argument('--frozen-config', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new private report; existing files are never overwritten.')
    paths = [args.training_manifest, args.phrase_model, *args.evaluation_manifest]
    validation_report = frozen = None
    if args.split == 'test':
        if not args.validation_report or not args.frozen_config:
            parser.error('Test scoring requires the earlier validation report and frozen config.')
        paths.extend((args.validation_report, args.frozen_config))
    input_hashes = {str(p.resolve()): sha256_file(p) for p in paths}
    training = load_collection(args.training_manifest)
    evaluation = sum((load_collection(p) for p in args.evaluation_manifest), [])
    binding = runtime_binding(args.phrase_model, args.training_manifest)
    if args.split == 'test':
        validation_report = json.loads(args.validation_report.read_text(encoding='utf-8'))
        frozen = json.loads(args.frozen_config.read_text(encoding='utf-8'))
        check_test_preflight(training, evaluation, validation_report, frozen, binding)
    else:
        select_inputs(training, evaluation, 'validation')
        if any(e.get('split') != 'validation' for e in evaluation):
            parser.error('Validation scoring cannot include test audio.')
    import torch
    torch.set_num_threads(2)
    result = collect_candidate_scores(training, evaluation, OfflinePhraseScorer(args.phrase_model),
                                      OfflineSpeakerEncoder(args.speaker_model_dir), binding, split=args.split,
                                      validation_report=validation_report, frozen=frozen)
    if (runtime_binding(args.phrase_model, args.training_manifest) != binding
            or any(sha256_file(Path(p)) != digest for p, digest in input_hashes.items())):
        raise ValueError('Bound inputs changed during scoring; no report was written.')
    write_new(args.output, result)
    print(f'Wrote a private {args.split} score report for {len(result["scores"])} clips. Runtime was not changed.')


if __name__ == '__main__':
    main()
