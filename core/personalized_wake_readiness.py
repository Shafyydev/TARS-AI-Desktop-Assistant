"""Check evidence for review of personalized wake; never enable it automatically.

Both the existing general production gate and the existing household validation
and held-out test policy must pass for the exact runtime artifacts. A successful
result permits human review only. The caller must not treat it as activation.
"""
import math
from datetime import datetime, timezone
from pathlib import Path

from training.hey_tars.assess_production_readiness import assess, file_sha256
from training.hey_tars.offline_personalized_verification import load_collection
from training.hey_tars.personalized_evaluation import calibrate, evaluate_test, fingerprint, identity
from training.hey_tars.validate_hey_tars_dataset import sha256_file
from training.hey_tars.validate_personalized_activation_dataset import parse_bool

ROOT = Path(__file__).resolve().parents[1]
BOUND_IMPLEMENTATION = {
    'candidate': ROOT / 'training/hey_tars/experimental_speaker_candidate.py',
    'candidate_variants': ROOT / 'training/hey_tars/probe_speaker_robustness.py',
    'candidate_collector': ROOT / 'training/hey_tars/collect_personalized_candidate_scores.py',
    'speaker_encoder': ROOT / 'training/hey_tars/offline_speaker_encoder.py',
    'speaker_lock': ROOT / 'training/hey_tars/speaker_model_lock.json',
    'speaker_helpers': ROOT / 'training/hey_tars/offline_personalized_verification.py',
    'dataset_validation': ROOT / 'training/hey_tars/validate_personalized_activation_dataset.py',
    'dataset_integrity': ROOT / 'training/hey_tars/validate_hey_tars_dataset.py',
    'personalized_evaluator': ROOT / 'training/hey_tars/personalized_evaluation.py',
    'general_gate': ROOT / 'training/hey_tars/assess_production_readiness.py',
    'phrase_scorer': ROOT / 'training/hey_tars/offline_phrase_scorer.py',
    'phrase_lock': ROOT / 'training/hey_tars/phrase_model_lock.json',
    'stream': ROOT / 'core/personalized_wake_stream.py',
    'conversation': ROOT / 'core/personalized_wake_conversation.py',
    'activation': ROOT / 'core/personalized_activation.py',
    'setup': ROOT / 'core/personalized_wake_setup.py',
    'readiness': ROOT / 'core/personalized_wake_readiness.py',
    'main': ROOT / 'main.py',
}


def runtime_binding(phrase_model, training_manifest):
    """Hash exact code, model, and verified enrollment evidence used at runtime."""
    training = load_collection(training_manifest)
    if not training or any(entry['split'] != 'train' for entry in training):
        raise ValueError('Runtime enrollment must come from training data only.')
    enrollment = [entry for entry in training if entry['speaker_id'] == 's001'
                  and entry['speaker_role'] == 'target' and parse_bool(entry['target_speaker']) is True]
    if not enrollment:
        raise ValueError('Target enrollment is missing.')
    for entry in training:
        if sha256_file(entry['audio_path']) != entry['sha256']:
            raise ValueError('Training audio differs from the manifest.')
    return {'phrase_model_sha256': file_sha256(Path(phrase_model)),
            'code_sha256': {name: file_sha256(path) for name, path in BOUND_IMPLEMENTATION.items()},
            'training_fingerprint': fingerprint([identity(entry) for entry in training]),
            'enrollment_fingerprint': fingerprint([identity(entry) for entry in enrollment])}


def _timestamp(value):
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if result.tzinfo is None:
            return None
        return result.astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError):
        return None


def _verified_scored_audio(manifests, report, split):
    if not isinstance(manifests, list) or not manifests:
        raise ValueError(f'Actual {split} audio manifests are required.')
    records = sum((load_collection(path) for path in manifests), [])
    if not records or any(entry['split'] != split for entry in records):
        raise ValueError(f'The {split} audio contains a different split.')
    if [identity(entry) for entry in records] != [identity(row) for row in report['scores']]:
        raise ValueError(f'The {split} scores do not match the supplied audio manifests.')
    return records


def check_for_review(*, general, validation_scores, personalized_frozen, test_scores,
                     validation_manifests, test_manifests, personalized_microphone,
                     phrase_model, training_manifest):
    """Return review eligibility; invalid or incomplete evidence fails closed."""
    result = {'decision': 'NOT_READY', 'runtime_enable_allowed': False, 'failures': []}
    try:
        binding = runtime_binding(phrase_model, training_manifest)
        if not isinstance(binding, dict) or not binding.get('phrase_model_sha256') or not binding.get('code_sha256'):
            raise ValueError('Runtime model and code identity is missing.')
        general_result = assess(general['positive_manifest'], general['negative_manifests'],
                                general['test_report'], general['microphone'],
                                calibration=general['validation_report'], frozen_config=general['frozen_config'],
                                model_sha256=binding['phrase_model_sha256'])
        if general_result['decision'] != 'PASS':
            raise ValueError('Existing production evidence gate did not pass.')
        if validation_scores.get('models') != {'runtime_binding': binding} or test_scores.get('models') != {'runtime_binding': binding}:
            raise ValueError('Personalized scores do not bind the runtime artifacts.')
        if any(report.get('scoring_recipe') != 'fixed_two_centroid_candidate_v1'
               or report.get('collector_sha256') != binding['code_sha256']['candidate_collector']
               for report in (validation_scores, test_scores)):
            raise ValueError('Personalized scores were not collected using the bound candidate.')
        validation_audio = _verified_scored_audio(validation_manifests, validation_scores, 'validation')
        test_audio = _verified_scored_audio(test_manifests, test_scores, 'test')
        # Preserve the already selected trial thresholds; never retune on test.
        expected = calibrate(validation_scores, minimum=20, phrase_grid=(.1,), speaker_grid=(.55,))
        frozen_without_time = {key: value for key, value in personalized_frozen.items() if key != 'frozen_at_utc'}
        if expected.get('status') != 'frozen_for_independent_test_only' or frozen_without_time != expected:
            raise ValueError('Personalized validation and frozen configuration differ.')
        if (expected['training_fingerprint'] != binding['training_fingerprint']
                or expected['enrollment_fingerprint'] != binding['enrollment_fingerprint']):
            raise ValueError('Runtime enrollment differs from the validated enrollment.')
        validation_start = _timestamp(validation_scores.get('started_at_utc'))
        validation_end = _timestamp(validation_scores.get('completed_at_utc'))
        frozen_at = _timestamp(personalized_frozen.get('frozen_at_utc'))
        test_start = _timestamp(test_scores.get('started_at_utc'))
        test_end = _timestamp(test_scores.get('completed_at_utc'))
        if (not validation_start or not validation_end or not frozen_at or not test_start or not test_end
                or not validation_start <= validation_end <= frozen_at <= test_start <= test_end <= datetime.now(timezone.utc)):
            raise ValueError('Personalized thresholds were not frozen before the test.')
        mic_time = _timestamp(personalized_microphone.get('recorded_at'))
        device = personalized_microphone.get('device')
        if (personalized_microphone.get('status') != 'pass'
                or personalized_microphone.get('evidence_type') != 'physical_microphone'
                or personalized_microphone.get('runtime_binding') != binding
                or personalized_microphone.get('phrase_threshold') != expected['phrase_threshold']
                or personalized_microphone.get('speaker_threshold') != expected['speaker_threshold']
                or not isinstance(device, str) or not device.strip()
                or not mic_time or not frozen_at <= mic_time <= datetime.now(timezone.utc)):
            raise ValueError('A matching personalized physical microphone assessment is required.')
        threshold = float(general_result['accepted_threshold'])
        if not math.isfinite(threshold) or threshold != expected['phrase_threshold']:
            raise ValueError('General and personalized phrase thresholds differ.')
        personal_result = evaluate_test(test_scores, expected)
        per_speaker = personal_result['per_speaker']
        if (per_speaker['s001']['activation_rate'] < .95
                or any(per_speaker[s]['phrase_recall'] < .95 for s in ('s001', 's002', 's003'))
                or any(metrics['activated'] != 0 for speaker, metrics in per_speaker.items() if speaker != 's001')):
            raise ValueError('Personalized held-out test did not meet the existing targets.')
        if runtime_binding(phrase_model, training_manifest) != binding:
            raise ValueError('Runtime inputs changed while checking the evidence.')
        if any(sha256_file(entry['audio_path']) != entry['sha256'] for entry in validation_audio + test_audio):
            raise ValueError('Personalized audio changed while checking the evidence.')
        result['decision'] = 'READY_FOR_REVIEW'
        result['phrase_threshold'] = threshold
        result['speaker_threshold'] = expected['speaker_threshold']
        result['microphone_device'] = device
        result['evidence_summary'] = {'general': general_result.get('evidence', {}),
                                      'household_test': per_speaker, 'microphone_device': device}
    except Exception as exc:
        result['failures'].append(str(exc) or 'Evidence is missing, invalid, mismatched, or did not meet the required gates.')
    return result
