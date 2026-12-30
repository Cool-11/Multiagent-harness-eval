import unittest
import comparison as c


class ComparisonTest(unittest.TestCase):
    def test_plan(self):
        plan = c.freeze(['codex', 'dsh'], 8000)
        self.assertEqual([a['id'] for a in plan['agents']], ['codex', 'dsh'])
        self.assertEqual(plan['task'], 'regex-log')
        for agents in (['pi'], ['pi', 'pi'], ['pi', '../claude']):
            with self.assertRaises(ValueError):
                c.freeze(agents, 8000)

    def test_second_call_blocked(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            ledger = c.Ledger(Path(tmp), c.freeze(['codex', 'dsh'], 4000))
            self.assertTrue(ledger.reserve())
            self.assertEqual(ledger.held, 4000)
            ledger.settle()
            self.assertFalse(ledger.reserve())
            self.assertEqual((ledger.spent, ledger.calls), (2000, 1))
            with self.assertRaises(FileExistsError):
                c.Ledger(Path(tmp), ledger.plan)

    def test_fixture_requires_correlated_tool_result(self):
        from fixture_cli import delivered
        result = dict(type='tool_result', tool_use_id='write_1', content='ok')
        body = dict(messages=[dict(content=[result])])
        self.assertTrue(delivered(body))
        result['is_error'] = True
        self.assertFalse(delivered(body))
        self.assertFalse(delivered(dict(input=[dict(type='function_call_output', call_id='wrong')])))

    def test_grading(self):
        self.assertEqual(c.grade(r'(?<=IP )\d{4}-\d{2}-\d{2}'), 1)
        self.assertEqual(c.grade(r'\d{4}-\d{2}-\d{2}'), 0)
        self.assertIsNone(c.grade(None))
        self.assertIsNone(c.grade('['))

    def test_no_dispatch_if_insufficient(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            report = c.run(c.freeze(['codex','pi'],3999), Path(tmp))
            self.assertEqual([s['state'] for s in report['slots']], ['blocked','blocked'])
            self.assertEqual(report['paid_micro_cny'], 0)
            self.assertFalse(report['comparable'])
            self.assertIsNone(report['pass_rate'])

    def test_delivery_rejects_failed_command_and_unrelated_text(self):
        import fixture_cli as f
        bad = dict(type='function_call_output', call_id='write_1', output='Process exited with code 1')
        self.assertFalse(f.delivered({'input': [bad]}))
        self.assertFalse(f.success('dsh', b'{"type":"final","text":"EVAL_LOCAL_OK","reason":{"kind":"error"}}'))
        self.assertFalse(f.success('codex', b'{"type":"turn.completed"}'))
        for name in ('pi', 'opencode', 'claude'):
            self.assertFalse(f.success(name, b'{"type":"error"}'))

    def test_no_score_for_contaminated_or_out_of_bounds_file(self):
        import fixture_cli as f
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'regex.txt'
            self.assertIsNone(f.submission(path, f.PATTERN))
            path.write_text('not the fixture output')
            self.assertIsNone(f.submission(path, f.PATTERN))
            path.write_text(f.PATTERN)
            self.assertEqual(f.submission(path, f.PATTERN), f.PATTERN)
            alias = path.with_suffix('.copy')
            alias.hardlink_to(path)
            self.assertIsNone(f.submission(path, f.PATTERN))

    def test_changed_version_and_untrusted_image_are_rejected(self):
        from pathlib import Path
        plan = c.freeze(['pi', 'dsh'], 5000)
        plan['agents'][1]['version'] = 'changed'
        with self.assertRaises(ValueError):
            c.run(plan, Path('unused'))
        with self.assertRaises(ValueError):
            c.freeze(['pi', 'dsh'], 5000, 'other-image')

    def test_tool_output_frozen_before_terminal(self):
        import fixture_cli as f
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'regex.txt'
            path.write_text('wrong')
            original = f.snapshot(path)
            self.assertEqual(c.grade(f.submission(path, original)), 0)
            path.write_text(f.PATTERN)
            self.assertIsNone(f.submission(path, original))

    def test_interrupted_request_pauses_rest_without_retry(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import io
        import json
        class Client:
            stdin = io.StringIO()
            settings = dict.fromkeys(('system','tools','max_tokens','thinking','temperature',
                                      'top_p','tool_choice'), '0'*64)
            stdout = [json.dumps({'request': settings})]
            def wait(self):
                return 1
            def poll(self):
                return 1
        with tempfile.TemporaryDirectory() as tmp, patch('subprocess.Popen') as launch:
            launch.return_value.__enter__.return_value = Client()
            report = c.run(c.freeze(['pi', 'dsh'], 10000, 'sha256:'+'0'*64), Path(tmp))
            first, second = report['slots']
            self.assertEqual(first['held_micro_cny'], 4000)
            self.assertEqual((first['state'], second['state']), ('needs_review', 'paused'))
            self.assertEqual(launch.call_count, 1)
            cmd = launch.call_args.args[0]
            self.assertEqual(cmd[cmd.index('--network')+1], 'none')
            self.assertIn('--read-only', cmd)
            self.assertIn('65534:65534', cmd)
            self.assertEqual([x.split('/')[-1] for x in cmd if x.endswith(':ro')],
                             ['fixture_cli.py:ro', 'preflight.py:ro'])


    def test_timeout_removes_only_named_container(self):
        import tempfile
        from pathlib import Path
        from threading import Event
        from unittest.mock import MagicMock, patch
        with tempfile.TemporaryDirectory() as tmp, patch('subprocess.Popen') as launch, \
                patch('subprocess.run') as cleanup:
            ledger = c.Ledger(Path(tmp), c.freeze(['pi', 'dsh'], 10000))
            ledger.plan['timeout_ms'] = 20
            killed = Event()
            proc = MagicMock()
            proc.kill.side_effect = killed.set
            def wait_for_kill():
                self.assertTrue(killed.wait(3))
                return 1
            proc.wait.side_effect = wait_for_kill
            launch.return_value.__enter__.return_value = proc
            slot = {'state': 'unavailable'}
            self.assertIsNone(c.isolated(ledger.plan['agents'][0], ledger, slot, 'fixture'))
            cmd = launch.call_args.args[0]
            self.assertEqual(cleanup.call_args.args[0], ['docker','rm','-f',cmd[cmd.index('--name')+1]])
            self.assertEqual(slot['state'], 'timeout')

    def test_each_slot_enforces_request_cap(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            ledger = c.Ledger(Path(tmp), c.freeze(['pi', 'dsh'], 30000))
            for _ in range(2):
                self.assertTrue(ledger.reserve())
                ledger.settle()
            self.assertFalse(ledger.reserve())
            self.assertEqual(ledger.calls, 2)


    def test_config_differences_never_make_a_fixture_comparable(self):
        settings = dict.fromkeys(('system','tools','max_tokens','thinking','temperature',
                                  'top_p','tool_choice'), '0'*64)
        first = dict(protocol='messages', settings=[settings])
        second = dict(protocol='messages', settings=[dict(settings, thinking='1'*64)])
        self.assertEqual(c.differences([first, first]), ['synthetic'])
        self.assertEqual(c.differences([first, second]), ['synthetic', 'thinking'])
        self.assertEqual(c.differences([first, dict(protocol='responses', settings=[])]),
                         ['synthetic', 'protocol', 'unknown'])
