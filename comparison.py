"""Run isolated local CLI comparisons. Never dispatch to a remote model."""
import argparse
import hashlib
import re
import json
import subprocess
import time
import uuid
from threading import Timer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REGISTRY = json.loads((ROOT / 'benchmarks/agents.json').read_text())


def freeze(agents, budget, image=None):
    registry = {a['id']: a for a in REGISTRY['agents']}
    if (not isinstance(agents, list) or len(agents) < 2
            or any(not isinstance(a, str) or a not in registry for a in agents)
            or len(set(agents)) != len(agents) or type(budget) is not int
            or not 0 <= budget <= 1000000):
        raise ValueError('Invalid comparison')
    if image is not None and not re.fullmatch(r'sha256:[a-f0-9]{64}', image):
        raise ValueError('Invalid image')
    return dict(REGISTRY, image=image, agents=[registry[a].copy() for a in agents], budget_micro_cny=budget)


class Ledger:
    """One durable journal per batch. No replay of interrupted requests."""
    def __init__(self, root, plan):
        self.plan = plan
        self.path = root / 'ledger.jsonl'
        self.path.touch(exist_ok=False)
        self.spent = self.held = self.calls = self.slot_calls = 0
        self.checkpoint()

    def checkpoint(self):
        import os
        with self.path.open('a') as f:
            f.write(json.dumps(dict(calls=self.calls, spent=self.spent, held=self.held)) + '\n')
            f.flush()
            os.fsync(f.fileno())

    def reserve(self):
        limit = self.plan['max_calls_per_slot']
        reserve = self.plan['reserve_micro_cny']
        if (self.held or self.spent + reserve > self.plan['budget_micro_cny']
                or self.slot_calls >= limit or self.calls >= len(self.plan['agents']) * limit):
            return False
        self.calls += 1
        self.slot_calls += 1
        self.held = reserve
        self.checkpoint()
        return True

    def settle(self):
        if not self.held:
            raise ValueError('Missing reservation')
        self.spent += 2000  # fixed synthetic price per served response
        self.held = 0
        self.checkpoint()


def grade(artifact):
    import execute
    if artifact is None:
        return None
    try:
        return execute.grade(artifact.encode(), None, 'local')
    except (re.error, ValueError, OverflowError):
        return None


IMAGE = 'harness-eval:6a'


def digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def isolated(agent, ledger, slot, image):
    name = 'eval-' + uuid.uuid4().hex
    command = ['docker', 'run', '--rm', '--pull=never', '--name', name, '--network', 'none',
               '--read-only', '--user', '65534:65534', '--tmpfs', '/tmp:exec,size=512m',
               '--cap-drop=ALL', '--security-opt=no-new-privileges', '--pids-limit', '256',
               '--memory', '2g', '--cpus', '2', '-i']
    for script in ('fixture_cli.py', 'preflight.py'):
        command.extend(['-v', str(ROOT / script) + ':/runner/' + script + ':ro'])
    command.extend([image, agent['id'], agent['version'], ledger.plan['prompt']])
    deadline = time.monotonic() + ledger.plan['timeout_ms'] / 1000
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as proc:
        def terminate():
            slot['state'] = 'timeout'
            proc.kill()
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=12)

        timer = Timer(ledger.plan['timeout_ms'] / 1000, terminate)
        timer.start()
        artifact = None
        try:
            for line in proc.stdout:
                data = json.loads(line)
                if data.get('timeout'):
                    slot['state'] = 'timeout'
                elif 'request' in data:
                    if time.monotonic() >= deadline or not ledger.reserve():
                        slot['state'] = 'blocked'
                        proc.stdin.write('no\n')
                    else:
                        slot['events'].append('request')
                        slot['settings'].append(data['request'])
                        proc.stdin.write('ok\n')
                    proc.stdin.flush()
                elif data.get('tool_result'):
                    slot['events'].append('tool_result')
                elif data.get('settled'):
                    ledger.settle()
                    slot['events'].append('response')
                elif data.get('terminal'):
                    artifact = data['artifact']
            if (proc.wait() == 0 and ledger.slot_calls == 2 and not ledger.held
                    and slot['state'] not in ('blocked', 'timeout')):
                return artifact
        finally:
            timer.cancel()
            if proc.poll() is None:
                terminate()
            timer.join()


def differences(slots):
    reasons = ['synthetic']
    if len({s['protocol'] for s in slots}) > 1:
        reasons.append('protocol')
    if any(not s['settings'] for s in slots):
        reasons.append('unknown')
    for key in ('system', 'tools', 'thinking', 'max_tokens', 'temperature', 'top_p', 'tool_choice'):
        if len({r[key] for s in slots for r in s['settings']}) > 1:
            reasons.append(key)
    return reasons


def run(plan, root):
    if plan != freeze([a['id'] for a in plan['agents']], plan['budget_micro_cny'], plan['image']):
        raise ValueError('Registry changed')
    ledger = Ledger(root, plan)
    slots = []
    for index, agent in enumerate(plan['agents'], 1):
        slot = dict(agent, ordinal=index, state='unavailable', score=None, events=[], settings=[],
                    artifact_sha256=None, calls=0, elapsed_ms=0, spent_micro_cny=0, held_micro_cny=0)
        slots.append(slot)
        if ledger.held:
            slot['state'] = 'paused'
            continue
        if ledger.spent + plan['reserve_micro_cny'] > plan['budget_micro_cny']:
            slot['state'] = 'blocked'
            continue
        start = time.monotonic()
        before = ledger.spent
        ledger.slot_calls = 0
        try:
            if not plan['image']:
                raise ValueError('CLI image required')
            artifact = isolated(agent, ledger, slot, plan['image'])
            if artifact is not None:
                payload = artifact.encode()
                (root / f'{index}.txt').write_bytes(payload)
                slot['artifact_sha256'] = hashlib.sha256(payload).hexdigest()
                slot['events'].extend(['terminal', 'artifact'])
                slot['score'] = grade(artifact)
                slot['state'] = 'scored' if slot['score'] is not None else 'verification_error'
                slot['events'].append(slot['state'])
        except (OSError, ValueError, subprocess.SubprocessError):
            if slot['state'] not in ('timeout', 'blocked'):
                slot['state'] = 'unavailable'
        if ledger.held:
            slot['state'] = 'needs_review'
        elif slot['state'] == 'unavailable' and ledger.slot_calls:
            slot['state'] = 'incomplete'
        slot.update(elapsed_ms=int((time.monotonic()-start)*1000), calls=ledger.slot_calls,
                    spent_micro_cny=ledger.spent-before, held_micro_cny=ledger.held)
    scores = [s['score'] for s in slots if s['score'] is not None]
    return dict(version=1, plan_digest=digest(plan), product_run=False, comparable=False,
                differences=differences(slots), paid_micro_cny=0, slots=slots,
                pass_rate=sum(scores)/len(scores) if scores else None)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--agents', nargs='+', default=[a['id'] for a in REGISTRY['agents']])
    parser.add_argument('--budget', type=int, default=30000)
    parser.add_argument('--plan', type=Path)
    args = parser.parse_args()
    if args.plan:
        plan = json.loads(args.plan.read_text())
    else:
        image = None
        if args.budget >= REGISTRY['reserve_micro_cny']:
            image = subprocess.check_output(['docker', 'image', 'inspect', IMAGE, '--format', '{{.Id}}'],
                                            timeout=10, text=True).strip()
        plan = freeze(args.agents, args.budget, image)
    args.output.mkdir(parents=True)
    (args.output / 'plan.json').write_text(json.dumps(plan))
    report = run(plan, args.output)
    tmp = args.output / 'report.tmp'
    tmp.write_text(json.dumps(report, indent=2))
    tmp.replace(args.output / 'report.json')
    print([(s['id'], s['state'], s['score']) for s in report['slots']])
