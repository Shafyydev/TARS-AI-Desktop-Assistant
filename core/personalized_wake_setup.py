"""Load local evidence and prepare reviewed wake dependencies, without auto-enabling.

This module only acts on an explicitly supplied private config. No recordings or
reports are uploaded. A readiness PASS permits human review, not activation.
"""
import hashlib
import importlib
import json
import sys
from pathlib import Path

from core.personalized_wake_readiness import check_for_review, runtime_binding
from core.personalized_wake_stream import PreparedWakeEngine

ROOT = Path(__file__).resolve().parents[1]
_GENERAL_KEYS = ('positive_manifest', 'test_report', 'microphone', 'validation_report', 'frozen_config')
_PERSONAL_KEYS = ('personalized_validation', 'personalized_frozen', 'personalized_test', 'personalized_microphone')


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _resolve(base, value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('A local evidence path is missing.')
    path = Path(value).expanduser()
    return (path if path.is_absolute() else base / path).resolve()


def inspect_bundle(config_path):
    """Check evidence and bind its files for a later explicit review decision."""
    path = Path(config_path).resolve()
    config = json.loads(path.read_text(encoding='utf-8'))
    base = path.parent
    phrase_model = _resolve(base, config['phrase_model'])
    training_manifest = _resolve(base, config['training_manifest'])
    speaker_model_dir = _resolve(base, config['speaker_model_dir'])
    if not speaker_model_dir.is_dir():
        raise ValueError('Speaker model directory is unavailable.')
    paths = {key: _resolve(base, config[key]) for key in _GENERAL_KEYS + _PERSONAL_KEYS}
    negatives = config.get('negative_manifests')
    if not isinstance(negatives, list) or not negatives:
        raise ValueError('At least one negative manifest is required.')
    negative_paths = [_resolve(base, value) for value in negatives]
    validation_manifests = config.get('personalized_validation_manifests')
    test_manifests = config.get('personalized_test_manifests')
    if not isinstance(validation_manifests, list) or not validation_manifests or not isinstance(test_manifests, list) or not test_manifests:
        raise ValueError('Personalized validation and test audio manifests are required.')
    validation_paths = [_resolve(base, value) for value in validation_manifests]
    test_paths = [_resolve(base, value) for value in test_manifests]
    all_paths = [path, phrase_model, training_manifest, *paths.values(), *negative_paths, *validation_paths, *test_paths]
    before = {str(p): _sha(p) for p in all_paths}
    read = lambda p: json.loads(p.read_text(encoding='utf-8'))
    general = {key: read(paths[key]) for key in _GENERAL_KEYS}
    general['negative_manifests'] = [read(p) for p in negative_paths]
    review = check_for_review(general=general, validation_scores=read(paths['personalized_validation']),
                              personalized_frozen=read(paths['personalized_frozen']),
                              test_scores=read(paths['personalized_test']),
                              validation_manifests=validation_paths, test_manifests=test_paths,
                              personalized_microphone=read(paths['personalized_microphone']), phrase_model=phrase_model,
                              training_manifest=training_manifest)
    if before != {str(p): _sha(p) for p in all_paths}:
        raise ValueError('Evidence files changed during review.')
    binding = runtime_binding(phrase_model, training_manifest)
    if before != {str(p): _sha(p) for p in all_paths}:
        raise ValueError('Evidence files changed during review.')
    return {'decision': review['decision'], 'runtime_enable_allowed': False,
            'failures': review['failures'], 'phrase_threshold': review.get('phrase_threshold'),
            'speaker_threshold': review.get('speaker_threshold'), 'evidence_hashes': before,
            'microphone_device': review.get('microphone_device'),
            'evidence_summary': review.get('evidence_summary'), 'runtime_binding': binding,
            'phrase_model': str(phrase_model), 'training_manifest': str(training_manifest),
            'speaker_model_dir': str(speaker_model_dir), 'config_path': str(path)}


def prepare_reviewed_engine(snapshot, *, reviewed):
    """Prepare an engine only after explicit human review of matching evidence."""
    if reviewed is not True or snapshot.get('decision') != 'READY_FOR_REVIEW':
        raise ValueError('Wake setup requires a passing gate and explicit review.')
    if not isinstance(snapshot.get('microphone_device'), str) or not snapshot['microphone_device'].strip():
        raise ValueError('A reviewed microphone device is required.')
    current = inspect_bundle(snapshot['config_path'])
    if current != snapshot:
        raise ValueError('Evidence changed after review; review it again.')
    # Training modules historically use script-style imports. Restrict loading
    # to this repository, and reject a conflicting preloaded module.
    training_root = (ROOT / 'training/hey_tars').resolve()
    names = ('experimental_speaker_candidate', 'offline_personalized_verification',
             'offline_speaker_encoder', 'offline_phrase_scorer', 'probe_speaker_robustness',
             'personalized_evaluation', 'validate_hey_tars_dataset', 'validate_personalized_activation_dataset')
    for name in names:
        loaded = sys.modules.get(name)
        if loaded is not None and Path(getattr(loaded, '__file__', '')).resolve().parent != training_root:
            raise ValueError('A conflicting wake module is already loaded.')
    if str(training_root) not in sys.path:
        sys.path.insert(0, str(training_root))
    candidate = importlib.import_module('experimental_speaker_candidate')
    speaker = importlib.import_module('offline_speaker_encoder')
    phrase = importlib.import_module('offline_phrase_scorer')
    personal = importlib.import_module('offline_personalized_verification')
    for name in names:
        loaded = sys.modules.get(name)
        if loaded is not None and Path(getattr(loaded, '__file__', '')).resolve().parent != training_root:
            raise ValueError('A conflicting wake module was loaded.')
    training = personal.load_collection(snapshot['training_manifest'])
    enrollment = [entry for entry in training if entry['split'] == 'train' and entry['speaker_id'] == 's001'
                  and entry['speaker_role'] == 'target' and str(entry['target_speaker']).lower() in ('true', '1', 'yes')]
    encoder = speaker.OfflineSpeakerEncoder(snapshot['speaker_model_dir'])
    centroids = candidate.build_centroids(enrollment, encoder)
    phrase_scorer = phrase.OfflinePhraseScorer(snapshot['phrase_model'])
    if inspect_bundle(snapshot['config_path']) != snapshot:
        raise ValueError('Wake evidence changed during initialization.')
    return PreparedWakeEngine(phrase_scorer, encoder, centroids, candidate._embed_samples,
                              phrase_threshold=snapshot['phrase_threshold'], speaker_threshold=snapshot['speaker_threshold'],
                              expected_device=snapshot['microphone_device'])


def request_reviewed_engine(config_path, reviewer):
    """Only a passing gate followed by explicit review can prepare an engine."""
    snapshot = inspect_bundle(config_path)
    if snapshot['decision'] != 'READY_FOR_REVIEW':
        raise ValueError('Hey TARS readiness evidence is incomplete or did not pass.')
    if reviewer(snapshot) is not True:
        raise ValueError('Hey TARS was not enabled.')
    return prepare_reviewed_engine(snapshot, reviewed=True)
