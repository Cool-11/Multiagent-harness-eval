import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import regex_log as runner


def evidence(status='passed', name='test_regex_matches_dates'):
    return {'results': {'summary': {'tests': 1, 'passed': int(status == 'passed'),
                                    'failed': int(status == 'failed'), 'skipped': 0},
                        'tests': [{'name': name, 'status': status}]}}


class RegexLogTests(unittest.TestCase):
    def test_reward_requires_matching_test(self):
        self.assertEqual(runner.score('1\n', evidence()), 1)
        self.assertEqual(runner.score('0\n', evidence('failed')), 0)
        for reward, report in [('0', {}), ('0', evidence('skipped')), ('1', evidence('failed')),
                               ('0', evidence()), ('1', evidence(name='unrelated')),
                               ('0', {'results': {'tests': []}}), ('2', evidence())]:
            with self.subTest(report=report), self.assertRaises(ValueError):
                runner.score(reward, report)

    def test_invalid_summary(self):
        damaged = evidence()
        damaged['results']['summary']['failed'] = 1
        with self.assertRaises(ValueError):
            runner.score('1', damaged)
        skipped = evidence()
        skipped['results']['summary']['skipped'] = 1
        with self.assertRaises(ValueError):
            runner.score('1', skipped)

    def test_tampering_fails_before_execution(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner, 'docker') as docker:
            root = Path(tmp)
            target = root / 'regex-log' / 'instruction.md'
            target.parent.mkdir()
            target.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'instruction.md'):
                runner.fetch_file(root, 'regex-log/instruction.md', '0' * 64)
            docker.assert_not_called()
            self.assertEqual(target.read_bytes(), b'changed')

    def test_near_miss_changes_one_rule(self):
        oracle = b'25[0-5] / 25[0-5]'
        self.assertEqual(runner.near_miss(oracle), b'25[0-6] / 25[0-6]')
        with self.assertRaises(ValueError):
            runner.near_miss(b'no matching constraint')

    def test_missing_or_broken_evidence_is_not_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'reward.txt').write_text('0')
            for content in [None, '{', 'null', '{"results":[]}']:
                if content is not None:
                    (root / 'ctrf.json').write_text(content)
                with self.assertRaises((ValueError, OSError)):
                    runner.read_score(root)

    def test_single_submission_is_not_calibration(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source.txt'
            source.write_bytes(b'test')
            with patch.object(runner, 'oracle', side_effect=AssertionError):
                self.assertEqual(runner.samples(source, None), [('submission', b'test', None)])
            self.assertEqual(source.read_bytes(), b'test')

    def test_timeout_cannot_count_as_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(runner, 'verify', side_effect=TimeoutError('deadline')), patch('builtins.print'):
                result = runner.evaluate(root, 'submission', b'a', None, None)
            self.assertEqual(result['status'], 'error')
            self.assertIsNone(result['upstream_score'])
            self.assertIsNone(json.loads((root / 'submission' / 'result.json').read_text())['upstream_score'])
