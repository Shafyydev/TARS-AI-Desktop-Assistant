import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'training' / 'hey_tars'))
import freeze_personalized_candidate as freeze
from test_hey_tars_runtime_readiness import fixture


class PersonalizedFreezeTests(unittest.TestCase):
    def test_freeze_preserves_fixed_thresholds_and_existing_file(self):
        binding, _, validation, _, _ = fixture()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            report, training, model, output = [root / n for n in ('validation.json', 'train.json', 'model.onnx', 'frozen.json')]
            report.write_text(json.dumps(validation), encoding='utf-8')
            training.write_text('{}', encoding='utf-8')
            model.write_bytes(b'fixture')
            argv = ['freeze', '--validation-report', str(report), '--training-manifest', str(training),
                    '--phrase-model', str(model), '--output', str(output)]
            with patch.object(sys, 'argv', argv), patch.object(freeze, 'runtime_binding', return_value=binding):
                freeze.main()
                data = json.loads(output.read_text())
                self.assertEqual((data['phrase_threshold'], data['speaker_threshold']), (.1, .55))
                original = output.read_bytes()
                with self.assertRaises(SystemExit):
                    freeze.main()
                self.assertEqual(output.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
