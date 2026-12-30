"""Build a deterministic, allowlisted demo. Local private views never enter the archive."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent


def render(rows):
    template = (ROOT/'tools/offline.html').read_text(encoding='utf8')
    payload = json.dumps(rows, ensure_ascii=True, sort_keys=True).replace('<', r'\u003c')
    return template.replace('/*ROWS*/', payload).encode()


def build(output):
    files = {}
    for name, source in [('practice.py', 'practice.py'), ('verify.py', 'tools/verify_demo.py')]:
        files[name] = (ROOT/source).read_text(encoding='utf8').encode()
    report = subprocess.check_output([sys.executable, '-I', '-B', str(ROOT/'practice.py')])
    files['report.json'] = report.replace(b'\r\n', b'\n')
    files['index.html'] = render(json.loads(report))
    files['README.txt'] = (
        '打开 index.html 查看离线对照组。仅含合成数据，无产品排名。\n'
        '使用 Python 3.11+ 运行 python -I -B verify.py 校验并重放四个样例。\n'
        '使用 python -I -B practice.py --stdio 通过 JSONL 交互。历史与容器模式需完整仓库。\n'
        '清单用于检测意外修改。请先对照发布渠道提供的 SHA-256 核对压缩包。\n').encode()
    files['SHA256SUMS'] = ''.join(
        f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name, data in sorted(files.items())).encode()
    with zipfile.ZipFile(output, 'x') as archive:
        for name, data in sorted(files.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--view', nargs='+', type=Path)
    args = parser.parse_args()
    if args.view:
        rows = [row for path in args.view for row in json.loads(path.read_text(encoding='utf8'))]
        with args.output.open('xb') as stream:
            stream.write(render(rows))
    else:
        build(args.output)
