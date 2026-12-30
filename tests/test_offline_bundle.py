from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile


class OfflineBundleTests(unittest.TestCase):
    def test_reproducible_archive_replay_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('a.zip', 'b.zip'):
                subprocess.run([sys.executable, '-B', '-m', 'offline_bundle', str(root/name)], check=True)
            self.assertEqual((root/'a.zip').read_bytes(), (root/'b.zip').read_bytes())
            with zipfile.ZipFile(root/'a.zip') as archive:
                self.assertEqual(set(archive.namelist()), {
                    'practice.py', 'verify.py', 'report.json', 'index.html', 'SHA256SUMS', 'README.txt'})
                archive.extractall(root)
            def verify():
                return subprocess.run([sys.executable, '-I', '-B', 'verify.py'], cwd=root, capture_output=True)
            self.assertEqual(verify().returncode, 0)
            (root/'report.json').write_bytes(b'[]')
            self.assertNotEqual(verify().returncode, 0)
