"""Score regex-log submissions with the pinned Terminal-Bench 2 verifier."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parent
CATALOG = json.loads((ROOT / 'benchmarks/candidates.json').read_text(encoding='utf8'))
TASK = next(task for task in CATALOG['tasks'] if task['id'] == 'regex-log')
IMAGE = TASK['docker_image']
TEST = 'test_regex_matches_dates'
CACHE = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.cache') / 'MultiagentEval' / 'upstream'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf8')


def fetch_file(root, relative, expected):
    path = root / relative
    if path.is_file():
        data = path.read_bytes()
    else:
        url = f"https://raw.githubusercontent.com/harbor-framework/terminal-bench-2/{TASK['revision']}/{relative}"
        with urllib.request.urlopen(url, timeout=45) as response:
            data = response.read()
    if sha(data) != expected:
        raise ValueError(f'SHA-256 mismatch: {relative}')
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return data


def prepare(cache, staging, calibration):
    """Copy only verified bytes to fresh staging, never mount the download cache."""
    for name, expected in TASK['sha256'].items():
        if not calibration and name.startswith('regex-log/solution/'):
            continue
        data = fetch_file(cache / TASK['revision'], name, expected)
        target = staging / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return staging / 'regex-log'


def docker(*args, timeout=90, log=None):
    proc = subprocess.run(['docker', *args], stdout=log or subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout)
    if log:
        log.write(proc.stderr)
    if proc.returncode:
        detail = proc.stderr.decode(errors='replace')[-600:]
        raise RuntimeError(f'docker {args[0]} exited {proc.returncode}: {detail}')
    return proc.stdout.decode().strip() if not log else None


@contextmanager
def container(*args):
    cid = docker('create', '--cpus', '1', '--memory', '2g', '--workdir', '/app', *args)
    try:
        yield cid
    finally:
        docker('rm', '-f', cid)


def oracle(task):
    with container('--network', 'none', IMAGE, 'bash', '/solution/solve.sh') as cid:
        docker('cp', str(task / 'solution'), f'{cid}:/solution')
        docker('start', '-a', cid, timeout=900)
        target = task / 'oracle.txt'
        docker('cp', f'{cid}:/app/regex.txt', str(target))
        return target.read_bytes()


def near_miss(answer):
    # Change only the maximum IPv4 octet. Keep the expression compilable.
    if answer.count(b'25[0-5]') != 2:
        raise ValueError('Unexpected reference pattern')
    changed = answer.replace(b'25[0-5]', b'25[0-6]')
    re.compile(changed.decode().strip(), re.MULTILINE)
    return changed


def samples(submission, task):
    if submission is not None:
        return [('submission', submission.read_bytes(), None)]
    answer = oracle(task)
    return [('reference', answer, 1), ('near-miss', near_miss(answer), 0), ('blank', b'', 0)]


def score(reward, report):
    """A reward of zero alone also occurs when uvx or pytest failed to launch."""
    if not isinstance(report, dict) or not isinstance(report.get('results'), dict):
        raise ValueError('Invalid CTRF report')
    results = report['results']
    tests, summary = results.get('tests'), results.get('summary')
    if not (isinstance(tests, list) and len(tests) == 1 and isinstance(tests[0], dict)
            and isinstance(summary, dict)):
        raise ValueError('Expected one CTRF test')
    test = tests[0]
    name = str(test.get('name')).split('::')[-1]
    status = test.get('status')
    if name != TEST or status not in ('passed', 'failed'):
        raise ValueError('Missing expected test or invalid test status')
    passed = int(status == 'passed')
    if any(summary.get(key, 0) != 0 for key in ('skipped', 'pending', 'other')):
        raise ValueError('Unexpected extra CTRF outcomes')
    if (summary.get('tests'), summary.get('passed'), summary.get('failed')) != (1, passed, 1 - passed):
        raise ValueError('Contradictory CTRF summary')
    if reward.strip() != str(passed):
        raise ValueError('Reward and CTRF disagree')
    return passed


def read_score(folder):
    return score((folder / 'reward.txt').read_text(encoding='utf8'),
                 json.loads((folder / 'ctrf.json').read_text(encoding='utf8')))


def verify(task, payload, folder):
    with TemporaryDirectory() as temp:
        copy = Path(temp) / 'regex.txt'
        copy.write_bytes(payload)
        # Retry transient downloads only. The verifier itself still runs once.
        bootstrap = ('mkdir -p /logs/verifier; '
                     'echo \'Acquire::Retries "4";\' > /etc/apt/apt.conf.d/80eval-retries; '
                     'printf "retry = 4\\nretry-all-errors\\nconnect-timeout = 10\\n" > /root/.curlrc; '
                     'exec bash /tests/test.sh')
        with container(IMAGE, 'bash', '-ec', bootstrap) as cid:
            docker('cp', str(copy), f'{cid}:/app/regex.txt')
            docker('cp', str(task / 'tests'), f'{cid}:/tests')
            with (folder / 'verifier.log').open('wb') as log:
                docker('start', '-a', cid, timeout=900, log=log)
            docker('cp', f'{cid}:/logs/verifier/.', str(folder))
    return read_score(folder)


ERRORS = (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired)


def evaluate(root, name, data, expected, task):
    folder = root / name
    folder.mkdir()
    start = time.monotonic()
    row = dict(sample=name, input_sha256=sha(data), expected=expected, upstream_score=None,
               status='error')
    try:
        actual = verify(task, data, folder)
        row.update(upstream_score=actual,
                   status='scored' if expected is None or actual == expected else 'mismatch')
    except ERRORS as error:
        row['error'] = str(error)
    row['elapsed_seconds'] = round(time.monotonic() - start, 3)
    save(folder / 'result.json', row)
    print(f"{name}: {row['status']} reward={row['upstream_score']}", flush=True)
    return row


def run(args):
    start = datetime.now(timezone.utc)
    run_id = start.strftime('%Y%m%dT%H%M%SZ-') + uuid.uuid4().hex[:10]
    root = args.runs / run_id
    root.mkdir(parents=True)
    print(root, flush=True)
    calibration = args.submission is None
    report = dict(id=run_id, started_at=start.isoformat(), task='regex-log',
                  mode='calibration' if calibration else 'submission', product_run=False,
                  revision=TASK['revision'], image=IMAGE, verifier='tests/test.sh',
                  source_files={k: v for k, v in TASK['sha256'].items()
                                if calibration or '/solution/' not in k},
                  status='error', results=[])
    save(root / 'report.json', report)
    try:
        with TemporaryDirectory() as tmp:
            task = prepare(args.cache, Path(tmp), calibration)
            # Pull only when missing. Docker verifies the exact manifest digest.
            try:
                docker('image', 'inspect', IMAGE, '--format', '{{.Id}}')
            except RuntimeError:
                docker('pull', IMAGE, timeout=600)
            report['image_id'] = docker('image', 'inspect', IMAGE, '--format', '{{.Id}}')
            entries = samples(args.submission, task)
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                futures = [pool.submit(evaluate, root, *entry, task) for entry in entries]
                report['results'] = [job.result() for job in futures]
        if all(row['status'] == 'scored' for row in report['results']):
            report['status'] = 'calibrated' if calibration else 'scored'
    except ERRORS as error:
        report['error'] = str(error)
        print(error, file=sys.stderr)
    finally:
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        save(root / 'report.json', report)
    return 2 if report['status'] == 'error' else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--submission', type=Path, help='Score one file instead of calibrating')
    parser.add_argument('--cache', type=Path, default=CACHE)
    parser.add_argument('--runs', type=Path, default=ROOT / 'runs/regex-log')
    parser.add_argument('--jobs', type=int, choices=(1, 2, 3), default=1)
    return run(parser.parse_args())


if __name__ == '__main__':
    sys.exit(main())
