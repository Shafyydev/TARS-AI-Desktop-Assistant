import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'training' / 'hey_tars'))
from collect_personalized_candidate_scores import check_test_preflight, collect_candidate_scores
from test_hey_tars_runtime_readiness import fixture


class CandidateCollectionTests(unittest.TestCase):
    def setUp(self):
        self.binding, _, self.validation, self.frozen, test = fixture()
        self.training = [{**self.validation['training_evidence'][0], 'speaker_role': 'target',
                          'target_speaker': True, 'audio_path': Path('train.wav')}]
        self.evaluation = [{**r, 'audio_path': Path(f"{r['sha256']}.wav")} for r in test['scores']]

    def test_separate_test_preflight_passes_but_overlap_and_wrong_recipe_fail(self):
        check_test_preflight(self.training, self.evaluation, self.validation, self.frozen, self.binding)
        for mutation in ('overlap', 'split', 'recipe', 'early_freeze'):
            evaluation, validation, frozen = copy.deepcopy((self.evaluation, self.validation, self.frozen))
            if mutation == 'overlap':
                evaluation[0]['source_id'] = validation['scores'][0]['source_id']
            elif mutation == 'split':
                evaluation[0]['split'] = 'validation'
            elif mutation == 'recipe':
                validation['scoring_recipe'] = 'other'
            else:
                frozen['frozen_at_utc'] = '2024-01-01T00:00:00+00:00'
            with self.assertRaises(ValueError, msg=mutation):
                check_test_preflight(self.training, evaluation, validation, frozen, self.binding)

    def test_no_test_scoring_without_a_freeze(self):
        with patch('collect_personalized_candidate_scores.build_centroids') as enroll:
            with self.assertRaises(ValueError):
                collect_candidate_scores(self.training, self.evaluation, object(), object(), self.binding, split='test')
            enroll.assert_not_called()


if __name__ == '__main__':
    unittest.main()
