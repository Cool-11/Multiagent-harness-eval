import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import calibrate


class CalibrationTest(unittest.TestCase):
    def test_no_execution_if_corrupted(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            task = dict(revision='test', sha256={'missing': '0'*64})
            with self.assertRaises(FileNotFoundError):
                calibrate.stage(task, folder, folder)
            (folder / 'test').mkdir()
            (folder / 'test/missing').write_bytes(b'corrupt')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                calibrate.stage(task, folder, folder)
            self.assertFalse((folder / 'missing').exists())

    def test_invalid_is_not_zero(self):
        rows = [{'sample': 'reference', 'valid': True, 'exact': True, 'score': 1},
                {'sample': 'misplaced', 'valid': True, 'exact': False, 'score': 0.7},
                {'sample': 'missing', 'valid': False, 'exact': False, 'score': None}]
        self.assertTrue(calibrate.accept(rows))
        rows[2]['score'] = 0
        self.assertFalse(calibrate.accept(rows))


    def test_submission_is_frozen_without_following_links(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / 'source'
            source.mkdir()
            record = source / 'F001.txt'
            record.write_bytes(b'test')
            target = base / 'frozen'
            self.assertEqual(len(calibrate.freeze_tree(source, target)), 64)
            record.write_bytes(b'edit')
            self.assertEqual((target / 'F001.txt').read_bytes(), b'test')
            (source / 'F002.txt').hardlink_to(record)
            with self.assertRaises(ValueError):
                calibrate.freeze_tree(source, base / 'other')
