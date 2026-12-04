"""Synthetic policy tests. A passing fixture is not real readiness evidence."""
import copy
import unittest
from pathlib import Path
from unittest.mock import patch

from core.personalized_wake_readiness import check_for_review
from training.hey_tars.personalized_evaluation import calibrate, fingerprint


def row(speaker, split, index):
    return {'speaker_id': speaker, 'split': split, 'sha256': f'{split}-{speaker}-{index}',
            'source_id': f'{split}-{speaker}', 'session_id': f'{split}-{speaker}',
            'phrase_score': .8, 'speaker_score': .95 if speaker == 's001' else .1}


def fixture():
    enrollment = [{'speaker_id': 's001', 'split': 'train', 'sha256': 'train-hash',
                   'source_id': 'train-source', 'session_id': 'train-session'}]
    binding = {'phrase_model_sha256': 'a' * 64, 'code_sha256': {'candidate': 'b' * 64, 'candidate_collector': 'c' * 64},
               'training_fingerprint': fingerprint(enrollment), 'enrollment_fingerprint': fingerprint(enrollment)}
    def report(split, when):
        return {'report_type': 'personalized_clip_scores_v1', 'split': split, 'created_at_utc': when,
                'started_at_utc': when, 'completed_at_utc': when,
                'scoring_recipe': 'fixed_two_centroid_candidate_v1', 'collector_sha256': 'c' * 64,
                'models': {'runtime_binding': binding}, 'enrollment': enrollment,
                'training_evidence': enrollment, 'phrase_model_inference_performed': True,
                'speaker_model_inference_performed': True,
                'scores': [row(s, split, i) for s in ('s001', 's002', 's003') for i in range(20)]}
    validation = report('validation', '2025-01-01T00:00:00+00:00')
    frozen = {**calibrate(validation, minimum=20, phrase_grid=(.1,), speaker_grid=(.55,)),
              'frozen_at_utc': '2025-01-02T00:00:00+00:00'}
    test = report('test', '2025-01-03T00:00:00+00:00')
    general = {'positive_manifest': {}, 'negative_manifests': [], 'test_report': {}, 'microphone': {},
               'validation_report': {}, 'frozen_config': {}}
    return binding, general, validation, frozen, test


class RuntimeReadinessTests(unittest.TestCase):
    def check(self, values, gate=None, mic_change=None, audio_change=False):
        binding, general, validation, frozen, test = values
        mic = {'status': 'pass', 'evidence_type': 'physical_microphone', 'runtime_binding': binding,
               'phrase_threshold': .1, 'speaker_threshold': .55, 'device': 'fixture mic',
               'recorded_at': '2025-01-03T00:00:00+00:00'}
        if mic_change:
            mic.update(mic_change)
        validation_audio = [{**r, 'audio_path': Path(r['sha256'])} for r in validation['scores']]
        test_audio = [{**r, 'audio_path': Path(r['sha256'])} for r in test['scores']]
        if audio_change:
            test_audio[0]['sha256'] = 'different-audio'
        with patch('core.personalized_wake_readiness.runtime_binding', return_value=binding), \
             patch('core.personalized_wake_readiness.assess', return_value=gate or {'decision': 'PASS', 'accepted_threshold': '.1'}), \
             patch('core.personalized_wake_readiness.load_collection', side_effect=lambda path: validation_audio if path == 'validation' else test_audio), \
             patch('core.personalized_wake_readiness.sha256_file', side_effect=lambda path: path.name):
            return check_for_review(general=general, validation_scores=validation, personalized_frozen=frozen,
                                    test_scores=test, validation_manifests=['validation'], test_manifests=['test'], personalized_microphone=mic,
                                    phrase_model='unused', training_manifest='unused')

    def test_consistent_fixture_permits_review_but_never_enables_runtime(self):
        result = self.check(fixture())
        self.assertEqual(result['decision'], 'READY_FOR_REVIEW')
        self.assertFalse(result['runtime_enable_allowed'])

    def test_general_gate_failure_is_not_bypassed(self):
        result = self.check(fixture(), {'decision': 'FAIL', 'accepted_threshold': None})
        self.assertEqual(result['decision'], 'NOT_READY')
        self.assertFalse(result['runtime_enable_allowed'])

    def test_wrong_or_unbound_microphone_is_rejected(self):
        for change in ({'device': ''}, {'runtime_binding': {}}, {'recorded_at': '2024-01-01T00:00:00+00:00'},
                       {'speaker_threshold': .1}):
            self.assertEqual(self.check(fixture(), mic_change=change)['decision'], 'NOT_READY')

    def test_score_records_must_match_actual_audio_manifest(self):
        self.assertEqual(self.check(fixture(), audio_change=True)['decision'], 'NOT_READY')

    def test_model_mismatch_early_test_and_non_target_activation_fail(self):
        for mutation in ('binding', 'timestamp', 'non_target', 'extra_non_target', 'coverage', 'threshold'):
            values = list(copy.deepcopy(fixture()))
            if mutation == 'binding':
                values[4]['models'] = copy.deepcopy(values[4]['models'])
                values[4]['models']['runtime_binding']['phrase_model_sha256'] = 'c' * 64
            elif mutation == 'timestamp':
                values[4]['started_at_utc'] = '2025-01-01T12:00:00+00:00'
            elif mutation == 'non_target':
                values[4]['scores'][20]['speaker_score'] = 1.0
            elif mutation == 'extra_non_target':
                extra = row('s004', 'test', 0)
                extra['speaker_score'] = 1.0
                values[4]['scores'].append(extra)
            elif mutation == 'coverage':
                values[4]['scores'].pop()
            else:
                values[3]['phrase_threshold'] = .5
            result = self.check(values)
            self.assertEqual(result['decision'], 'NOT_READY', mutation)
            self.assertFalse(result['runtime_enable_allowed'])


if __name__ == '__main__':
    unittest.main()
