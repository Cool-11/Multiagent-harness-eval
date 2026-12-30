"""Verify the pinned candidate inventory, then calibrate InfoOrgBench offline."""
import argparse
import json
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
import urllib.request
import uuid

from regex_log import CACHE, CATALOG, ROOT, docker, save, sha


IMAGE = 'python@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7'


def stage(task, cache, target, download=False):
    for name, expected in task['sha256'].items():
        source = cache / task['revision'] / name
        if not source.exists() and download:
            url = task['repository'].replace('github.com', 'raw.githubusercontent.com')
            with urllib.request.urlopen(url + '/' + task['revision'] + '/' + name, timeout=45) as f:
                data = f.read()
        else:
            data = source.read_bytes()
        if sha(data) != expected:
            raise ValueError('SHA-256 mismatch: ' + name)
        if not source.exists():
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(data)
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def freeze_tree(source, target):
    """Copy bounded plain-text submissions only. No links or special files."""
    manifest = {}
    remaining = 512

    def visit(path, depth):
        nonlocal remaining
        remaining -= 1
        info = path.lstat()
        if (remaining < 0 or depth > 8 or stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError('Invalid workspace entry')
        relative = path.relative_to(source)
        if stat.S_ISDIR(info.st_mode):
            (target / relative).mkdir()
            for child in path.iterdir():
                visit(child, depth + 1)
        elif (depth and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
              and path.suffix == '.txt' and info.st_size <= 65536):
            data = path.read_bytes()
            (target / relative).write_bytes(data)
            manifest[relative.as_posix()] = sha(data)
        else:
            raise ValueError('Expected a workspace of ordinary .txt files')

    visit(source, 0)
    return sha(json.dumps(manifest, sort_keys=True).encode())


def accept(rows):
    if [r['sample'] for r in rows] != ['reference', 'misplaced', 'missing']:
        return False
    good, near, invalid = rows
    return (good['valid'] and good['exact'] and good['score'] == 1
            and near['valid'] and not near['exact'] and 0 <= near['score'] < 1
            and not invalid['valid'] and invalid['score'] is None)


def calibrate(download, workspace=None):
    inventory = []
    with TemporaryDirectory() as tmp:
        for i, task in enumerate(CATALOG['tasks']):
            target = Path(tmp) / str(i)
            stage(task, CACHE, target, download)
            if task['id'] == 'Recap/mini-002':
                package = target
            inventory.append(dict(task=task['id'], revision=task['revision'],
                                  verified_files=len(task['sha256'])))
        mounts = []
        tree = None
        if workspace is not None:
            frozen = Path(tmp) / 'submission'
            tree = freeze_tree(workspace, frozen)
            mounts = ['-v', str(frozen) + ':/submission:ro']
        rows = json.loads(docker('run', '--rm', '--pull=never', '--network', 'none',
                                 '--read-only', '--tmpfs', '/tmp:size=128m', '--user', '65534:65534',
                                 '--cap-drop=ALL', '--security-opt=no-new-privileges',
                                 '-v', str(package) + ':/package:ro',
                                 '-v', str(ROOT / 'tools/infoorg_calibration.py') + ':/check.py:ro',
                                 *mounts, IMAGE, 'python', '-IB', '/check.py'))
    submission = None
    if tree is not None:
        submission = rows.pop()
        if submission['sample'] != 'submission' or not accept(rows):
            raise ValueError('Uncalibrated result')
        submission['tree_sha256'] = tree
    return dict(inventory=inventory, task='Recap/mini-002', image=IMAGE, samples=rows,
                calibrated=accept(rows), submission=submission, product_run=False, paid_micro_cny=0)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--download', action='store_true', help='Fetch missing pinned files')
    parser.add_argument('--workspace', type=Path, help='Score a Recap/mini-002 workspace copy')
    args = parser.parse_args()
    report = calibrate(args.download, args.workspace)
    folder = ROOT / 'runs/calibration' / uuid.uuid4().hex
    folder.mkdir(parents=True)
    save(folder / 'report.json', report)
    print(folder, report)
    raise SystemExit(0 if report['calibrated'] else 2)
