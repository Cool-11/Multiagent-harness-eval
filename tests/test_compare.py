import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from compare import export, matrix, check_score


class MatrixTests(unittest.TestCase):
    def test_layers_and_zero(self):
        rows = [dict(run_id=str(i), product='codex', model='flash', task='Recap/mini-001',
                     batch=batch, score=0.0) for i, batch in enumerate(['signed', 'pending', 'excluded'])]
        header, codex, dsh, *_ = matrix(rows)
        self.assertEqual(len(header), 3)
        self.assertEqual(codex[1:], ['0.000000', '0.000000'])
        self.assertEqual(dsh[1:], ['', ''])
        with self.assertRaises(ValueError):
            matrix(rows + rows[:1])

    def test_invalid_score(self):
        for score in [1.2, -0.1, float('nan'), None, True, 0.4]:
            with self.assertRaises(ValueError):
                check_score(score, 0.5)

    def test_offline_export_preserves_history(self):
        rows = [dict(run_id='example', task='Recap/mini-001', product='dsh',
                     model='flash', batch='pending', score=0.5)]
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'report'
            with patch('socket.socket', side_effect=AssertionError), patch('subprocess.Popen', side_effect=AssertionError):
                export(rows, target)
                with self.assertRaises(FileExistsError):
                    export(rows, target)
            with (target / 'matrix.csv').open(encoding='utf-8-sig') as stream:
                table = list(csv.reader(stream))
            self.assertEqual(len(table), 6)
            self.assertEqual(table[2], ['DSH', '0.500000'])
            self.assertIn('pending', (target / 'matrix.md').read_text(encoding='utf8'))
