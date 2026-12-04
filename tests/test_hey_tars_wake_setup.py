"""Setup remains opt-in and fail-closed; fixtures are not real evidence."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.personalized_wake_setup import inspect_bundle, prepare_reviewed_engine, request_reviewed_engine


class WakeSetupTests(unittest.TestCase):
    def test_inspection_binds_local_evidence_without_enabling_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            keys = ('positive_manifest', 'test_report', 'microphone', 'validation_report', 'frozen_config',
                    'personalized_validation', 'personalized_frozen', 'personalized_test', 'personalized_microphone')
            for key in keys:
                (root / f'{key}.json').write_text('{}', encoding='utf-8')
            (root / 'negative.json').write_text('{}', encoding='utf-8')
            (root / 'validation-audio.json').write_text('{}', encoding='utf-8')
            (root / 'test-audio.json').write_text('{}', encoding='utf-8')
            (root / 'training.json').write_text('{}', encoding='utf-8')
            (root / 'model.onnx').write_bytes(b'fixture')
            (root / 'speaker').mkdir()
            config = {key: f'{key}.json' for key in keys}
            config.update(negative_manifests=['negative.json'], training_manifest='training.json',
                          phrase_model='model.onnx', speaker_model_dir='speaker',
                          personalized_validation_manifests=['validation-audio.json'],
                          personalized_test_manifests=['test-audio.json'])
            path = root / 'config.json'
            path.write_text(json.dumps(config), encoding='utf-8')
            result = {'decision': 'READY_FOR_REVIEW', 'failures': [], 'phrase_threshold': .1,
                      'speaker_threshold': .55, 'microphone_device': 'fixture mic', 'evidence_summary': {}}
            with patch('core.personalized_wake_setup.check_for_review', return_value=result), \
                 patch('core.personalized_wake_setup.runtime_binding', return_value={'fixture': True}):
                snapshot = inspect_bundle(path)
                self.assertEqual(snapshot['decision'], 'READY_FOR_REVIEW')
                self.assertFalse(snapshot['runtime_enable_allowed'])
                (root / 'test_report.json').write_text('{"changed":true}', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'changed after review'):
                    prepare_reviewed_engine(snapshot, reviewed=True)

    def test_failed_gate_or_declined_review_never_prepares_an_engine(self):
        with patch('core.personalized_wake_setup.inspect_bundle', return_value={'decision': 'NOT_READY'}), \
             patch('core.personalized_wake_setup.prepare_reviewed_engine') as prepare:
            with self.assertRaises(ValueError):
                request_reviewed_engine('missing', lambda _: True)
            prepare.assert_not_called()
        with patch('core.personalized_wake_setup.inspect_bundle', return_value={'decision': 'READY_FOR_REVIEW'}), \
             patch('core.personalized_wake_setup.prepare_reviewed_engine') as prepare:
            with self.assertRaises(ValueError):
                request_reviewed_engine('missing', lambda _: False)
            prepare.assert_not_called()
        with self.assertRaises(ValueError):
            prepare_reviewed_engine({'decision': 'READY_FOR_REVIEW'}, reviewed=False)


if __name__ == '__main__':
    unittest.main()
