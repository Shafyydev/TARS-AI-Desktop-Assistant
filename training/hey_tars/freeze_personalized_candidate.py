#!/usr/bin/env python3
"""Freeze the fixed personalized candidate after validation and before testing."""
import argparse
from datetime import datetime, timezone
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from core.personalized_wake_readiness import runtime_binding
from personalized_evaluation import calibrate, write_new
from validate_hey_tars_dataset import sha256_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--validation-report', required=True, type=Path)
    parser.add_argument('--training-manifest', required=True, type=Path)
    parser.add_argument('--phrase-model', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new private output; earlier evidence is preserved.')
    paths = (args.validation_report, args.training_manifest, args.phrase_model)
    before = {str(p.resolve()): sha256_file(p) for p in paths}
    report = json.loads(args.validation_report.read_text(encoding='utf-8'))
    binding = runtime_binding(args.phrase_model, args.training_manifest)
    if report.get('models') != {'runtime_binding': binding}:
        raise ValueError('Validation does not match the runtime artifacts.')
    if (report.get('scoring_recipe') != 'fixed_two_centroid_candidate_v1'
            or report.get('collector_sha256') != binding['code_sha256']['candidate_collector']):
        raise ValueError('Validation was not scored by the bound candidate collector.')
    result = calibrate(report, minimum=20, phrase_grid=(.1,), speaker_grid=(.55,))
    if result.get('status') != 'frozen_for_independent_test_only':
        raise ValueError('The fixed candidate did not meet validation targets.')
    if (result['training_fingerprint'] != binding['training_fingerprint']
            or result['enrollment_fingerprint'] != binding['enrollment_fingerprint']):
        raise ValueError('Validation enrollment differs from the runtime enrollment.')
    now = datetime.now(timezone.utc)
    try:
        started = datetime.fromisoformat(report['started_at_utc'].replace('Z', '+00:00'))
        ended = datetime.fromisoformat(report['completed_at_utc'].replace('Z', '+00:00'))
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError('Validation timing is incomplete.') from exc
    if not started.tzinfo or not ended.tzinfo or not started <= ended <= now:
        raise ValueError('Validation timing is invalid.')
    result['frozen_at_utc'] = now.isoformat()
    if (runtime_binding(args.phrase_model, args.training_manifest) != binding
            or any(sha256_file(Path(p)) != digest for p, digest in before.items())):
        raise ValueError('Evidence changed during threshold freeze.')
    write_new(args.output, result)
    print('Frozen candidate for a separate test; runtime remains disabled.')


if __name__ == '__main__':
    main()
