import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from replay import parse, render

FIX = Path(__file__).parent / 'fixtures'
CODEX = (FIX / 'codex.jsonl').read_bytes()
DSH = (FIX / 'dsh.jsonl').read_bytes()


class ReplayTests(unittest.TestCase):
    def test_repeatable_and_offline(self):
        with patch('socket.socket', side_effect=AssertionError), patch('subprocess.Popen', side_effect=AssertionError):
            for raw, source in [(CODEX, 'codex-exec'), (DSH, 'dsh-session')]:
                result = parse(raw, source)
                self.assertEqual(result, parse(raw, source))
                self.assertFalse(result['diagnostics'])
                self.assertEqual([e['source_line'] for e in result['events']], list(range(1, 8)))
                self.assertIn(result['source_sha256'], render(result))

    def test_nonzero_exit_and_recovery(self):
        events = parse(CODEX, 'codex-exec')['events']
        self.assertEqual([events[i]['status'] for i in (3, 5)], ['failed', 'success'])
        self.assertIsNone(events[3]['duration_ms'])
        self.assertEqual(events[3]['start_line'], 3)

    def test_interleaved(self):
        ev = parse(DSH, 'dsh-session')['events']
        self.assertEqual([(x['status'], x['start_line'], x['duration_ms']) for x in ev[4:6]],
                         [('failed', 4, 10), ('success', 3, 22)])
        self.assertEqual(ev[2]['call_id'], ev[5]['call_id'])
        self.assertNotEqual(ev[2]['call_id'], ev[4]['call_id'])

    def test_truncated(self):
        report = parse(b'\n'.join(DSH.splitlines()[:3]), 'dsh-session')
        self.assertEqual(report['events'][-1]['status'], 'unknown')
        self.assertIsNone(report['events'][-1]['duration_ms'])
        self.assertIn('missing_result', str(report['diagnostics']))

    def test_damaged_lines(self):
        raw = b'{"type":"turn.started"}\n{bad\n{"type":"future"}\n{"type":"turn.completed"}'
        result = parse(raw, 'codex-exec')
        self.assertEqual([d['source_line'] for d in result['diagnostics']], [2, 3])
        self.assertEqual(result['events'][-1]['source_line'], 4)
        self.assertIn('不完整', render(result))

    def test_session_boundaries(self):
        raw = b'\n'.join(DSH.splitlines()[:3] + [DSH.splitlines()[0], DSH.splitlines()[5]])
        result = parse(raw, 'dsh-session')
        self.assertIsNone(result['events'][-1]['start_line'])
        self.assertEqual(len(result['diagnostics']), 2)

    def test_missing_time_and_unknown_outcome(self):
        lines = DSH.splitlines()
        raw = b'\n'.join([lines[0], lines[2].replace(b'"time":110,', b''),
                          lines[5].replace(b',"isError":false', b'')])
        report = parse(raw, 'dsh-session')
        self.assertIsNone(report['events'][-1]['duration_ms'])
        self.assertEqual(report['events'][-1]['status'], 'unknown')
        self.assertEqual(report['diagnostics'][0]['code'], 'missing_outcome')

    def test_ambiguous_calls_never_guessed(self):
        lines = DSH.splitlines()
        raw = b'\n'.join([lines[0], lines[2], lines[2], lines[5]])
        result = parse(raw, 'dsh-session')
        self.assertIsNone(result['events'][-1]['start_line'])
        self.assertEqual([d['code'] for d in result['diagnostics']],
                         ['ambiguous_start', 'unmatched_result'])

    def test_no_untrusted_text(self):
        raw = DSH.replace(b'"read"', b'"SECRET"').replace(b'"a"', b'"SECRET"')
        raw += b'{"type":"SECRET","message":"C:/SECRET"}\n'
        result = parse(raw, 'dsh-session')
        self.assertNotIn('SECRET', json.dumps(result) + render(result))

    def test_wrong_source_or_no_data(self):
        for raw in [b'', b'bad', b'[]\n{}', b'{"type":"other"}', CODEX, DSH.splitlines()[0],
                    DSH.replace(b'"version":4', b'"version":999')]:
            with self.assertRaises(ValueError):
                parse(raw, 'dsh-session')

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / 'source'
            dest = root / 'out'
            cmd = [sys.executable, '-m', 'replay', 'codex-exec', str(original), str(dest)]
            original.write_bytes(b'{"type":"SECRET"}')
            result = subprocess.run(cmd, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b'SECRET', result.stderr)
            self.assertFalse(dest.exists())
            original.write_bytes(CODEX)
            subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(original.read_bytes(), CODEX)
            report = json.loads((dest / 'timeline.json').read_text(encoding='utf8'))
            self.assertEqual(report, parse(CODEX, 'codex-exec'))
            self.assertEqual((dest / 'timeline.md').read_text(encoding='utf8'), render(report))
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
