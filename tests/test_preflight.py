import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import preflight as p


def stream(*events):
    return b''.join(json.dumps(e).encode() + b'\n' for e in events)


class PreflightTests(unittest.TestCase):
    def test_local_server_and_adapter_isolation(self):
        from urllib.request import Request, urlopen
        def invoke(cmd, **options):
            if '--version' in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=b'1.0.0')
            env = options['env']
            self.assertEqual(env['ANTHROPIC_BASE_URL'].split(':')[1], '//127.0.0.1')
            self.assertNotEqual(env['HOME'], str(options['cwd']))
            body = dict(model=p.MODEL, stream=True, messages=[dict(role='user', content=p.PROMPT)])
            with urlopen(Request(env['ANTHROPIC_BASE_URL'] + '/v1/messages',
                                 data=json.dumps(body).encode()), timeout=3) as response:
                self.assertIn(p.ANSWER.encode(), response.read())
            out = stream(dict(type='result', subtype='success', is_error=False, result=p.ANSWER))
            return subprocess.CompletedProcess(cmd, 0, stdout=out)
        with patch('preflight.command', return_value=['fixture']), patch('subprocess.run', side_effect=invoke):
            row = p.probe('claude')
        self.assertEqual(row['state'], 'passed')
        self.assertEqual(row['calls'], 1)
        self.assertNotIn(p.PROMPT, json.dumps(row))

    def test_compare_conditions_separately_from_product_quality(self):
        def probe(name):
            req = p.observe(dict(model=p.MODEL, system=name, messages=[dict(role='user', content=p.PROMPT)]))
            return dict(state='passed', requests=[req])
        with patch('preflight.probe', side_effect=probe):
            report = p.check()
        self.assertTrue(report['same_model_id'])
        self.assertEqual(report['differences'], ['system'])
        self.assertFalse(report['comparable'])
        self.assertIsNone(report['score'])

    def test_extra_calls_and_unexpected_tools_fail_the_gate(self):
        request = p.observe(dict(model=p.MODEL, messages=[dict(role='user', content=p.PROMPT)]))
        for records in [[], [request, request], [dict(request, tool_count=1)],
                        [dict(request, model_match=False)], [dict(request, prompt_match=False)]]:
            self.assertFalse(p.matches_plan(records))
        self.assertTrue(p.matches_plan([request]))

    def test_terminal_and_content_required(self):
        pi = dict(type='message_end', message=dict(role='assistant', content=[
            dict(type='text', text=p.ANSWER)], stopReason='stop'))
        end = dict(type='agent_settled', aborted=False)
        self.assertTrue(p.confirm('pi', stream(pi, end)))
        self.assertFalse(p.confirm('pi', stream(pi)))
        self.assertFalse(p.confirm('pi', stream(pi, dict(end, aborted=True))))
        ok = dict(type='result', subtype='success', result=p.ANSWER, is_error=False)
        self.assertTrue(p.confirm('claude', stream(ok)))
        self.assertFalse(p.confirm('claude', stream(dict(ok, is_error=True))))
        self.assertFalse(p.confirm('claude', stream(dict(ok, result='wrong'))))
        message = dict(type='text', part=dict(text=p.ANSWER))
        stop = dict(type='step_finish', part=dict(reason='stop'))
        self.assertTrue(p.confirm('opencode', stream(message, stop)))
        self.assertFalse(p.confirm('opencode', stream(message, stop, dict(type='error'))))
        for name in p.AGENTS:
            for data in [b'', b'bad', b'[]', b'{}', b'{"type":"unexpected"}']:
                self.assertFalse(p.confirm(name, data))

    def test_no_user_credentials_or_config(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                'ANTHROPIC_API_KEY': 'SECRET', 'GITHUB_TOKEN': 'SECRET', 'NODE_OPTIONS': 'SECRET'}):
            env = p.environment(Path(tmp))
            self.assertNotIn('SECRET', str(env))
            self.assertEqual(env['HOME'], tmp)
            self.assertNotEqual(env.get('USERPROFILE'), os.getenv('USERPROFILE'))

    def test_unavailable_and_timeout_do_not_stop_batch(self):
        with patch('preflight.command', side_effect=[FileNotFoundError(), subprocess.TimeoutExpired('secret', 1),
                                                    OSError('SECRET')]):
            report = p.check()
        self.assertFalse(report['passed'])
        self.assertNotIn('SECRET', json.dumps(report))
        self.assertEqual([r['state'] for r in report['agents']], ['missing', 'timeout', 'error'])
        self.assertIsNone(report['score'])
        self.assertFalse(report['product_run'])
        self.assertFalse(report['comparable'])

    def test_request_evidence_not_just_process_success(self):
        good = dict(model=p.MODEL, messages=[dict(role='user', content=p.PROMPT)], system='SECRET', tools=[])
        request = p.observe(good)
        self.assertNotIn('SECRET', json.dumps(request))
        self.assertTrue(request['prompt_match'] and request['model_match'])
        self.assertFalse(p.observe(dict(good, model='other'))['model_match'])
        self.assertFalse(p.observe(dict(good, messages=[]))['prompt_match'])
        self.assertNotEqual(request['system_digest'], p.observe(dict(good, system='x'))['system_digest'])
