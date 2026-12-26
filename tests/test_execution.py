import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import execute as ex


def plan(*cases, **options):
    return dict(ex.DEMO, cases=list(cases)) | options


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'batch'

    def test_exact_reservation_release_and_block(self):
        report = ex.run(plan('pass', 'wrong', 'pass'), self.root)
        self.assertEqual([s['state'] for s in report['slots']], ['scored', 'scored', 'blocked'])
        self.assertEqual(report['calls'], 2)
        self.assertEqual(report['spent_micro_cny'], 4000)
        self.assertEqual(report['held_micro_cny'], 0)
        self.assertEqual(report['slots'][2]['reason'], 'budget')

    def test_preflight_zero_calls(self):
        for i, options in enumerate([{'budget_micro_cny': 3999}, {'max_calls': 0}]):
            with patch.object(ex.MockAgent, 'execute', side_effect=AssertionError):
                result = ex.run(plan('pass', **options), self.root / str(i))
            self.assertEqual(result['calls'], 0)
            self.assertIsNone(result['slots'][0]['score'])

    def test_validation_precedes_directory_creation(self):
        for key, value in [('max_calls', True), ('timeout_ms', 0), ('input_limit', -1),
                           ('budget_micro_cny', 2.5), ('provider', 'real'), ('cases', ['../x'])]:
            with self.assertRaises(ValueError):
                ex.run(plan('pass') | {key: value}, self.root)
        self.assertFalse(self.root.exists())

    def test_call_cap_and_retry(self):
        result = ex.run(plan('retry', 'pass', max_calls=1), self.root)
        self.assertEqual(result['calls'], 1)
        self.assertEqual(result['slots'][0]['preflights'], 2)
        self.assertEqual(result['slots'][1]['reason'], 'call_limit')

    def test_uncertain_spend_stops_queue(self):
        for case in ['timeout', 'missing', 'overrun']:
            request = plan(case, 'pass')
            first = ex.run(request, self.root / case)
            self.assertEqual(first['status'], 'needs_review')
            self.assertEqual(first['held_micro_cny'], 4000)
            self.assertEqual(first['calls'], 1)
            self.assertEqual(first['slots'][1]['state'], 'paused')
            self.assertEqual(ex.run(request, self.root / case), first)

    def test_preflight_failure_does_not_consume_budget(self):
        with patch.object(ex.MockAgent, 'preflight', side_effect=ConnectionError):
            result = ex.run(plan('pass'), self.root)
        self.assertEqual(result['slots'][0]['preflights'], 2)
        self.assertEqual(result['calls'], 0)
        self.assertEqual(result['held_micro_cny'], 0)

    def test_failure_after_send_remains_reserved(self):
        with patch.object(ex.MockAgent, 'execute', side_effect=ConnectionError):
            result = ex.run(plan('pass', 'pass'), self.root)
        self.assertEqual(result['status'], 'needs_review')
        self.assertEqual(result['calls'], 1)
        self.assertEqual(result['held_micro_cny'], 4000)

    def test_untrusted_grade_never_becomes_a_valid_score(self):
        with patch.object(ex, 'grade', return_value=None):
            result = ex.run(plan('pass'), self.root)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['slots'][0]['state'], 'verification_error')

    def test_crash_after_reservation(self):
        with patch.object(ex.MockAgent, 'execute', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                ex.run(plan('pass'), self.root)
        state = json.loads((self.root / 'report.json').read_text())
        self.assertEqual(state['held_micro_cny'], 4000)
        self.assertEqual(state['calls'], 1)
        with self.assertRaises(RuntimeError):
            ex.run(plan('pass'), self.root)

    def test_offline_scoring_and_replay(self):
        with patch('socket.socket', side_effect=AssertionError), patch('subprocess.Popen', side_effect=AssertionError):
            first = ex.run(plan('pass', 'wrong'), self.root)
            second = ex.run(plan('pass', 'wrong'), self.root)
        self.assertEqual(first, second)
        self.assertFalse(first['product_run'])
        self.assertEqual(first['paid_micro_cny'], 0)
        self.assertEqual([s['score'] for s in first['slots']], [1, 0])
        for name in ['001', '002']:
            folder = self.root / name
            self.assertTrue((folder / 'work' / 'regex.txt').is_file())
            self.assertIn('tool.end', (folder / 'timeline.md').read_text(encoding='utf8'))
        with self.assertRaises(ValueError):
            ex.run(plan('wrong'), self.root)

    def test_verifier_failure_still_charged(self):
        with patch.object(ex, 'grade', side_effect=RuntimeError('no verifier')):
            result = ex.run(plan('pass'), self.root)
        row = result['slots'][0]
        self.assertEqual(row['state'], 'verification_error')
        self.assertIsNone(row['score'])
        self.assertEqual(result['spent_micro_cny'], 2000)
        self.assertEqual(result['held_micro_cny'], 0)

    def test_cli_file_with_bom_and_official_zero(self):
        source = self.root.parent / 'plan.json'
        source.write_text(json.dumps(plan('wrong')), encoding='utf-8-sig')
        args = ['execute', '--plan', str(source), '--output', str(self.root), '--docker']
        with patch('sys.argv', args), patch('builtins.print'), patch.object(ex, 'grade', return_value=0) as grade:
            self.assertEqual(ex.main(), 0)
            self.assertEqual(grade.call_args.args[-1], 'docker')
        self.assertEqual(json.loads((self.root / 'report.json').read_text())['slots'][0]['score'], 0)
