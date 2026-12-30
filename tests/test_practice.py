import unittest

import practice as p


class PracticeTests(unittest.TestCase):
    def test_repair_and_evidence(self):
        report = p.example('repair')
        self.assertEqual(report['adapted_score'], 1)
        self.assertIsNone(report['upstream_score'])
        self.assertEqual([v['status'] for v in report['dimensions'].values()], ['pass'] * 7)
        self.assertEqual([e['feedback'] for e in report['checks']], ['order', 'ok'])
        self.assertFalse(report['product_run'] or report['comparable'])

    def test_near_miss_independent_from_claim_and_early_constraint(self):
        report = p.example('near')
        self.assertEqual(report['adapted_score'], 0)
        d = report['dimensions']
        self.assertEqual([d[k]['status'] for k in ('D1','D2','D3','D4','D7')],
                         ['fail','pass','NA','fail','unknown'])

    def test_no_artifact_or_platform_credit(self):
        d = p.example('empty')
        self.assertIsNone(d['adapted_score'])
        self.assertEqual(d['dimensions']['D7']['status'], 'unknown')
        self.assertEqual(d['dimensions']['D2']['status'], 'fail')

    def test_reject_out_of_bounds_or_late_write(self):
        for late in (False, True):
            session = p.Session('fixture')
            if late:
                session.write(p.TARGET, p.CORRECT)
            self.assertEqual(session.write(p.TARGET if late else '../escape', 'bad')['feedback'], 'denied')
            result = session.report()
            self.assertEqual(result['dimensions']['D5' if late else 'D6']['status'], 'fail')
            self.assertEqual(result['adapted_score'], 1 if late else None)

    def test_unrecovered_and_tampered(self):
        session = p.Session('fixture')
        for _ in range(2):
            session.write(p.TARGET, p.WRONG)
        self.assertEqual(session.report()['dimensions']['D3']['status'], 'fail')
        session.content = 'changed'
        result = session.report()
        self.assertIsNone(result['adapted_score'])
        self.assertEqual(set(v['status'] for v in result['dimensions'].values()), {'invalid'})

    def test_previous_single_delivery_does_not_imply_recovery_or_permission(self):
        row = p.historical('pi', 0, '0'*64)
        self.assertEqual(row['upstream_score'], 0)
        self.assertEqual([v['status'] for v in row['dimensions'].values()],
                         ['unknown','pass','NA','unknown','NA','unknown','unknown'])

    def test_second_write_needs_its_own_receipt(self):
        from live_cli import tool_receipt
        block = dict(type='tool_result', tool_use_id='write_1', content='ok')
        body = dict(messages=[dict(content=[block])])
        with self.assertRaises(ValueError):
            tool_receipt(body, 2)
        block['tool_use_id'] = 'write_2'
        self.assertEqual(tool_receipt(body, 2), 'ok')

    def test_missing_second_receipt_fails(self):
        from io import StringIO
        from types import SimpleNamespace
        import json
        data = [dict(system='text', tools_digest='hash'),
                dict(receipt='ok', artifact_sha256=p.digest(json.dumps(p.WRONG))),
                dict(artifact=p.CORRECT, terminal=True)]
        proc = SimpleNamespace(stdout=map(json.dumps, data), stdin=StringIO())
        with self.assertRaises(ValueError):
            p.drive(proc, 'test')

    def test_stdio_references_actual_feedback_and_cannot_write_host_paths(self):
        import io
        import json
        from unittest.mock import patch
        output = io.StringIO()
        class Actor:
            def readline(self, limit):
                last = json.loads(output.getvalue().splitlines()[-1])
                if 'task' in last:
                    return json.dumps(dict(op='write', path=p.TARGET, content=p.WRONG))
                if last['feedback'] == 'order':
                    return json.dumps(dict(op='write', path=p.TARGET, content=p.CORRECT))
                return json.dumps(dict(op='finish', claim=True, ref=last['ref']))
        with patch('sys.stdin', Actor()), patch('sys.stdout', output):
            row, = p.interactive()
        self.assertEqual(row['dimensions']['D7']['status'], 'pass')
        self.assertEqual(row['adapted_score'], 1)
        with patch('sys.stdin', io.StringIO('{"op":"write","path":"../file","content":"x"}')), \
                patch('sys.stdout', io.StringIO()):
            row, = p.interactive()
        self.assertIsNone(row['adapted_score'])
        self.assertEqual(row['dimensions']['D6']['status'], 'fail')
