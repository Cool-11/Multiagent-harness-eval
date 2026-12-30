import json
from pathlib import Path
import tempfile
import unittest

import live_eval as live


class LiveTests(unittest.TestCase):
    def test_limits_and_wrong_model(self):
        self.assertLessEqual(2 * live.RESERVE, 500000)
        self.assertLessEqual(10 * live.RESERVE, 2500000)
        for data in [{'model':'other'}, {'model':live.MODEL, 'usage':{}},
                     {'model':live.MODEL,'usage':dict(prompt_tokens=8,completion_tokens=4097)}]:
            with self.assertRaises(ValueError):
                live.receipt(data)

    def test_no_replay_unknown_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'calls'
            ledger = live.Ledger(path)
            with self.assertRaises(TimeoutError):
                ledger.call('codex', [{'role':'user', 'content':'hello'}], lambda _: (_ for _ in ()).throw(TimeoutError()))
            self.assertEqual(json.loads(path.read_text())['held'], live.RESERVE)
            with self.assertRaises(ValueError):
                ledger.call('dsh', [], lambda _: self.fail())
            with self.assertRaises(FileExistsError):
                live.Ledger(path)

    def test_no_dispatch_oversize_or_extra(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = live.Ledger(Path(tmp)/'calls')
            with self.assertRaises(ValueError):
                ledger.call('pi', [{'role':'user','content':'x'*100000}], lambda _: self.fail())
            def response(raw):
                data = json.loads(raw)
                self.assertEqual(data['thinking'], {'type':'disabled'})
                self.assertEqual(data['model'], 'deepseek-flash')
                return dict(model=live.MODEL, usage=dict(prompt_tokens=10, completion_tokens=20,
                            total_tokens=30, prompt_cache_hit_tokens=2, prompt_cache_miss_tokens=8))
            for i in range(2):
                ledger.call('pi', [{'role':'user','content':'hi'}], response)
            with self.assertRaises(ValueError):
                ledger.call('pi', [], lambda _: self.fail())

    def test_tool_adapter_uses_only_fixed_path(self):
        from live_cli import native_write
        pattern = "a'b; echo test"
        name, args = native_write('codex', [{'name':'exec_command'}], pattern)
        self.assertEqual(name,'exec_command')
        self.assertNotIn('echo', args['cmd'])
        self.assertTrue(args['cmd'].endswith('> /app/regex.txt'))
        for key in ('file_path','filePath','path'):
            name, args = native_write('pi', [dict(name='write',input_schema={'properties':{key:{}}})], pattern)
            self.assertEqual(args,{key:'/app/regex.txt','content':pattern})


    def test_metering_offpeak_cache_and_peak(self):
        row = dict(started=1798546980, finished=1798546983, inputs=5284, cached=4352, outputs=43)
        self.assertEqual(live.cost_fen_millionths(row), 119104)
        row.update(started=1798510980, finished=1798510982)
        self.assertEqual(live.cost_fen_millionths(row), 238208)

    def test_missing_key_or_ci_blocked(self):
        from unittest.mock import patch
        with patch.dict('os.environ', {}, clear=True), self.assertRaises(ValueError):
            live.DeepSeek()
        with patch.dict('os.environ', {'DEEPSEEK_API_KEY':'test','CI':'1'}), self.assertRaises(ValueError):
            live.DeepSeek()

    def test_balance_and_deadline_checked_per_call(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            balance = Mock(side_effect=[2 * live.RESERVE, 0])
            ledger = live.Ledger(Path(tmp)/'calls', balance=balance)
            send = Mock(side_effect=live.mock_send)
            ledger.call('pi', [], send)
            with self.assertRaisesRegex(ValueError, 'balance'):
                ledger.call('pi', [], send)
            self.assertEqual(send.call_count, 1)
            ledger.deadline = 0
            with self.assertRaisesRegex(ValueError, 'deadline'):
                ledger.call('pi', [], send)

    def test_scoring_does_not_clear_reconciliation_hold(self):
        row = dict(state='scored', held=0, calls=[{}, {}])
        for change in (None, -1, live.PER_AGENT + 1):
            self.assertFalse(live.reconciled(dict(row, balance_change_micro_cny=change)))
        self.assertTrue(live.reconciled(dict(row, balance_change_micro_cny=0)))

    def test_missing_terminal_evidence(self):
        from live_cli import terminal
        for name, event in [('pi', dict(type='agent_settled', aborted=False)),
                            ('claude', dict(type='result', subtype='success', result='ok'))]:
            self.assertFalse(terminal(name, json.dumps(event)))

    def test_reject_unverified_or_different_grading_record(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            evidence = folder / 'grade-1111111111'
            evidence.mkdir()
            (evidence/'reward.txt').touch()
            (evidence/'ctrf.json').touch()
            (folder/'regex.txt').write_bytes(b'data')
            row = dict(artifact_sha256=live.regex_log.sha(b'data'), score=0, evidence=evidence.name)
            record = dict(input_sha256=row['artifact_sha256'], upstream_score=0,
                          status='scored', sample=evidence.name)
            with patch.object(live.regex_log, 'read_score', return_value=0):
                for change in ({'sample':'other'}, {'status':'error'}, {'upstream_score':1}, {'input_sha256':'0'*64}):
                    (evidence/'result.json').write_text(json.dumps(dict(record, **change)))
                    with self.assertRaises(ValueError):
                        live.verified_artifact(folder, row)
                (evidence/'result.json').write_text(json.dumps(record))
                self.assertEqual(live.verified_artifact(folder, row), b'data')
