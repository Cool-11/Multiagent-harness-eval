"""Local serial agent executor. Only synthetic agents are available."""
import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from typing import Protocol
import uuid

import regex_log
import replay

DEMO = {
    'budget_micro_cny': 6000, 'max_calls': 3, 'timeout_ms': 1000,
    'input_limit': 1000, 'output_limit': 250,
    'input_price': 2, 'output_price': 8,
    'cases': ['pass', 'wrong', 'pass'],
}
CASES = {'pass', 'wrong', 'retry', 'timeout', 'missing', 'overrun'}
VERSION = 1


def cost(plan, inputs, outputs):
    """One CNY / million tokens is one micro-CNY / token."""
    return inputs * plan['input_price'] + outputs * plan['output_price']


def validate(plan):
    if not isinstance(plan, dict) or plan.keys() != DEMO.keys():
        raise ValueError('Unexpected or missing plan fields')
    for key in DEMO.keys() - {'cases'}:
        value = plan[key]
        minimum = 0 if key in ('max_calls', 'budget_micro_cny') else 1
        if type(value) is not int or value < minimum:
            raise ValueError(f'Invalid limit or price: {key}')
    cases = plan['cases']
    if (not isinstance(cases, list) or not cases
            or any(not isinstance(c, str) or c not in CASES for c in cases)):
        raise ValueError('Unknown or empty simulation cases')


@dataclass(frozen=True)
class Request:
    case: str
    workspace: Path
    input_limit: int
    output_limit: int
    timeout_ms: int


@dataclass(frozen=True)
class Receipt:
    inputs: int | None
    outputs: int | None
    elapsed_ms: int
    trace: bytes
    source: str


class Agent(Protocol):
    def preflight(self, request: Request, attempt: int) -> None: ...
    def execute(self, request: Request) -> Receipt: ...


class MockAgent:
    def preflight(self, request, attempt):
        if request.case == 'retry' and attempt == 1:
            raise ConnectionError('Synthetic preflight fault')

    def execute(self, request):
        # These are toy answers for the two-line local fixture only.
        pattern = r'\d{4}-\d{2}-\d{2}' if request.case == 'wrong' else r'(?<=IP )\d{4}-\d{2}-\d{2}'
        (request.workspace / 'regex.txt').write_text(pattern, encoding='utf8')
        events = [
            {'type': 'thread.started'}, {'type': 'turn.started'},
            {'type': 'item.started', 'item': {'id': 'write', 'type': 'file_change'}},
        ]
        elapsed = min(100, request.timeout_ms)
        if request.case == 'timeout':
            elapsed = request.timeout_ms + 1
        else:
            events += [{'type': 'item.completed', 'item': {
                'id': 'write', 'type': 'file_change', 'status': 'completed'}},
                {'type': 'turn.completed'}]
        trace = b''.join(json.dumps(event).encode() + b'\n' for event in events)
        inputs = None if request.case == 'missing' else min(request.input_limit, 600)
        outputs = request.output_limit + 1 if request.case == 'overrun' else min(request.output_limit, 100)
        return Receipt(inputs, outputs, elapsed, trace, 'codex-exec')


def grade(payload, folder, verifier):
    if verifier == 'local':
        sample = 'IP 2024-01-01\nother 2024-02-03'
        return int(re.findall(payload.decode(), sample, re.MULTILINE) == ['2024-01-01'])
    with TemporaryDirectory() as tmp:
        task = regex_log.prepare(regex_log.CACHE, Path(tmp), calibration=False)
        return regex_log.verify(task, payload, folder)


def checkpoint(root, report):
    temp = root / '.report.tmp'
    with temp.open('w', encoding='utf8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, root / 'report.json')


def dispatch(agent: Agent, plan, root, report, slot):
    ceiling = cost(plan, plan['input_limit'], plan['output_limit'])
    if report['calls'] >= plan['max_calls']:
        slot.update(state='blocked', reason='call_limit')
        return
    if report['spent_micro_cny'] + report['held_micro_cny'] + ceiling > plan['budget_micro_cny']:
        slot.update(state='blocked', reason='budget')
        return

    folder = root / slot['id']
    work = folder / 'work'
    work.mkdir(parents=True)
    request = Request(slot['case'], work, plan['input_limit'], plan['output_limit'], plan['timeout_ms'])
    for attempt in (1, 2):
        slot['preflights'] = attempt
        try:
            agent.preflight(request, attempt)
            break
        except ConnectionError:
            if attempt == 2:
                slot.update(state='preflight_error')
                return

    report['calls'] += 1
    report['held_micro_cny'] += ceiling
    slot.update(state='reserved', ceiling_micro_cny=ceiling)
    checkpoint(root, report)  # Never dispatch before this succeeds.
    receipt = None
    try:
        receipt = agent.execute(request)
        slot.update(inputs=receipt.inputs, outputs=receipt.outputs, simulated_ms=receipt.elapsed_ms)
        if type(receipt.elapsed_ms) is not int or not 0 <= receipt.elapsed_ms <= request.timeout_ms:
            raise TimeoutError
        for count, limit in [(receipt.inputs, request.input_limit), (receipt.outputs, request.output_limit)]:
            if type(count) is not int or not 0 <= count <= limit:
                raise ValueError('Unverified usage')
    except Exception as exc:
        # Even an unexpected adapter error cannot justify refunding a possible call.
        slot.update(state='needs_review', reason=type(exc).__name__)
        report['status'] = 'needs_review'
        checkpoint(root, report)
        if isinstance(receipt, Receipt):
            (folder / 'events.jsonl').write_bytes(receipt.trace)
        return

    amount = cost(plan, receipt.inputs, receipt.outputs)
    report['held_micro_cny'] -= ceiling
    report['spent_micro_cny'] += amount
    slot.update(state='settled', spent_micro_cny=amount)
    checkpoint(root, report)
    try:
        (folder / 'events.jsonl').write_bytes(receipt.trace)
        timeline = replay.parse(receipt.trace, receipt.source)
        regex_log.save(folder / 'timeline.json', timeline)
        (folder / 'timeline.md').write_text(replay.render(timeline), encoding='utf8')
        payload = (work / 'regex.txt').read_bytes()
        slot['artifact_sha256'] = regex_log.sha(payload)
        score = grade(payload, folder, report['verifier'])
        if type(score) is not int or score not in (0, 1):
            raise ValueError('Expected binary verification evidence')
        slot.update(state='scored', score=score)
    except regex_log.ERRORS as exc:
        slot.update(state='verification_error', reason=type(exc).__name__)


def run(plan, root, verifier='local'):
    validate(plan)
    if verifier not in ('local', 'docker'):
        raise ValueError('Unknown verifier')
    config = dict(version=VERSION, plan=plan, verifier=verifier, agent='mock', task='regex-log')
    if verifier == 'docker':
        config.update(image=regex_log.IMAGE, revision=regex_log.TASK['revision'])
    fingerprint = regex_log.sha(json.dumps(config, sort_keys=True).encode())
    try:
        root.mkdir(parents=True)
    except FileExistsError:
        if not (root / 'report.json').is_file():
            raise RuntimeError('Directory is occupied or initializing')
        saved = json.loads((root / 'report.json').read_text(encoding='utf8'))
        if saved['fingerprint'] != fingerprint:
            raise ValueError('Batch key already belongs to a different plan')
        if 'finished_at' not in saved:
            raise RuntimeError('Unfinished batch: inspect the journal before any new dispatch')
        return saved

    slots = [dict(id=f'{i:03}', case=c, state='queued', score=None)
             for i, c in enumerate(plan['cases'], 1)]
    report = dict(**config, fingerprint=fingerprint, product_run=False, paid_micro_cny=0,
                  started_at=datetime.now(timezone.utc).isoformat(), calls=0,
                  held_micro_cny=0, spent_micro_cny=0, status='running', slots=slots)
    checkpoint(root, report)
    agent = MockAgent()
    for slot in slots:
        if report['status'] == 'needs_review':
            slot['state'] = 'paused'
        else:
            dispatch(agent, plan, root, report, slot)
        checkpoint(root, report)
    if report['status'] == 'running':
        report['status'] = 'completed' if all(s['state'] == 'scored' for s in slots) else 'partial'
    report['finished_at'] = datetime.now(timezone.utc).isoformat()
    checkpoint(root, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, help='JSON plan, defaults to a budget-bound demo')
    parser.add_argument('--output', type=Path, help='One directory per budget and batch identity')
    parser.add_argument('--docker', action='store_true', help='Use the official verifier (requires network)')
    args = parser.parse_args()
    root = args.output or Path('runs/execution') / uuid.uuid4().hex
    try:
        plan = json.loads(args.plan.read_text(encoding='utf-8-sig')) if args.plan else DEMO
        report = run(plan, root, 'docker' if args.docker else 'local')
    except (ValueError, OSError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 2
    print(root / 'report.json')
    for slot in report['slots']:
        print(slot['id'], slot['case'], slot['state'], slot.get('reason', ''),
              'score:', slot['score'] if slot['score'] is not None else '-')
    print(report['status'], 'mock calls:', report['calls'], 'simulated micro-CNY:',
          report['spent_micro_cny'], 'held:', report['held_micro_cny'], 'paid: 0')
    return 0 if report['status'] == 'completed' else 2


if __name__ == '__main__':
    sys.exit(main())
