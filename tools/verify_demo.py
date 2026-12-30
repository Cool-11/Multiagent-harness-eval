"""Verify extracted files, then run the offline examples in an isolated interpreter."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
names = ['README.txt', 'index.html', 'practice.py', 'report.json', 'verify.py']
lines = []
for name in names:
    path = root/name
    if path.is_symlink() or not path.is_file():
        raise SystemExit('Missing or linked file: ' + name)
    lines.append(f'{sha256(path.read_bytes()).hexdigest()}  {name}')
if (root/'SHA256SUMS').read_text(encoding='ascii').splitlines() != lines:
    raise SystemExit('Checksum mismatch')
result = subprocess.check_output([sys.executable, '-I', '-B', str(root/'practice.py')], timeout=15)
if result.replace(b'\r\n', b'\n') != (root/'report.json').read_bytes():
    raise SystemExit('Replay mismatch')
print('Checksums and offline replay verified.')
