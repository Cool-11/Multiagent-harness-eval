"""Opt-in, single-round DeepSeek comparison. No credential enters a container."""
import argparse
from collections import Counter
from decimal import Decimal
from datetime import datetime, timedelta, timezone
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
from threading import Timer
import time
from tempfile import TemporaryDirectory
import uuid

import comparison
import regex_log

MODEL = 'deepseek-flash'
VERSION = 'DeepSeek-V4.1-Flash'
AGENTS = comparison.REGISTRY['agents']
# Text-only requests: bound serialized bytes and reserve extra template space.
MAX_BYTES, MAX_INPUT, MAX_OUTPUT = 64000, 80000, 4096
RESERVE = MAX_INPUT * 2 + MAX_OUTPUT * 8
PER_AGENT = 500000
BATCH = 2500000
TOOL = dict(type='function', function=dict(
    name='write_regex', description='Write the exact contents of /app/regex.txt once.',
    parameters=dict(type='object', properties={'pattern': {'type': 'string'}},
                    required=['pattern'], additionalProperties=False)))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def cost_fen_millionths(row):
    """Tariff estimate in 1e-8 CNY. Conservatively treat weekday holidays as peak."""
    def peak(timestamp):
        local = datetime.fromtimestamp(timestamp, timezone(timedelta(hours=8)))
        return local.weekday() < 5 and (9 <= local.hour < 12 or 14 <= local.hour < 18)
    multiplier = 2 if peak(row['started']) or peak(row['finished']) else 1
    return multiplier*(100*(row['inputs']-row['cached']) + 2*row['cached'] + 400*row['outputs'])


def receipt(data):
    require(data.get('model') == MODEL, 'unexpected model')
    usage = data.get('usage') or {}
    inputs = usage.get('prompt_tokens')
    outputs = usage.get('completion_tokens')
    cached = usage.get('prompt_cache_hit_tokens', 0)
    require(type(inputs) is int and 0 < inputs <= MAX_INPUT and type(outputs) is int
            and 0 <= outputs <= MAX_OUTPUT and type(cached) is int and 0 <= cached <= inputs
            and usage.get('total_tokens') == inputs + outputs
            and usage.get('prompt_cache_miss_tokens', inputs-cached) == inputs-cached,
            'unknown or out-of-range usage')
    # Round up fractions of a micro-yuan for each call.
    return dict(inputs=inputs, cached=cached, outputs=outputs, model=MODEL,
                peak_micro_cny=2*(inputs-cached)+8*outputs+(cached*4+99)//100,
                offpeak_micro_cny=inputs-cached+4*outputs+(cached*2+99)//100)


class Ledger:
    def __init__(self, path, balance=None):
        self.balance = balance
        self.deadline = time.monotonic() + 220
        self.path = path
        path.touch(exist_ok=False)
        self.counts = Counter()
        self.held = 0
        self.rows = []

    def record(self, data):
        with self.path.open('a', encoding='utf8') as f:
            f.write(json.dumps(data) + '\n')
            f.flush()
            os.fsync(f.fileno())

    def call(self, name, messages, send):
        require(name in {a['id'] for a in AGENTS} and not self.held and self.counts[name] < 2
                and (self.counts[name]+1)*RESERVE <= PER_AGENT
                and (sum(self.counts.values())+1)*RESERVE <= BATCH, 'budget or review stop')
        payload = dict(model=MODEL, messages=messages, max_tokens=MAX_OUTPUT, temperature=0,
                       thinking=dict(type='disabled'), stream=False)
        if not self.counts[name]:
            payload.update(tools=[TOOL], tool_choice='auto')
        raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()
        require(len(raw) <= MAX_BYTES, 'input limit')
        if not self.counts[name] and not self.balance:
            self.deadline = time.monotonic() + 220
        require(time.monotonic() < self.deadline, 'deadline exceeded')
        if self.balance:
            require(self.balance() >= RESERVE, 'insufficient balance')
            require(time.monotonic() < self.deadline, 'deadline exceeded')
        self.counts[name] += 1
        self.held = RESERVE
        meta = dict(agent=name, call=self.counts[name], request_sha256=regex_log.sha(raw),
                    bytes=len(raw), started=int(time.time()))
        self.record(dict(meta, held=self.held))
        answer = send(raw)
        row = dict(meta, **receipt(answer), held=0, finished=int(time.time()))
        self.record(row)
        self.rows.append(row)
        self.held = 0
        return answer


class DeepSeek:
    def __init__(self):
        self.key = os.environ.get('DEEPSEEK_API_KEY')
        require(self.key and not os.getenv('CI'), 'local key and non-CI session required')

    def request(self, path, raw=None):
        conn = http.client.HTTPSConnection('api.deepseek.com', timeout=75)
        try:
            conn.request('GET' if raw is None else 'POST', path, body=raw,
                         headers={'Authorization': 'Bearer '+self.key, 'Content-Type': 'application/json'})
            response = conn.getresponse()
            require(response.status == 200, 'DeepSeek HTTP ' + str(response.status))
            return json.loads(response.read(2000000))
        finally:
            conn.close()

    def check(self):
        models = self.request('/models')['data']
        require(any(m['id'] == MODEL and m.get('name') == VERSION for m in models), 'model unavailable')

    def balance(self):
        data = self.request('/user/balance')
        require(data['is_available'], 'account unavailable')
        value, = [d['total_balance'] for d in data['balance_infos'] if d['currency'] == 'CNY']
        return int(Decimal(value)*1000000)

    def send(self, raw):
        return self.request('/chat/completions', raw)

def task_prompt():
    key = 'regex-log/instruction.md'
    raw = (regex_log.CACHE / regex_log.TASK['revision'] / key).read_bytes()
    require(regex_log.sha(raw) == regex_log.TASK['sha256'][key], 'task changed')
    return (raw.decode().strip() + '\n\nUse the write_regex tool exactly once to submit the file. '
            'Pass its raw contents in pattern, with no Markdown or surrounding quotes. '
            'After the tool returns, briefly confirm delivery and stop.')


def mock_send(raw):
    data = json.loads(raw)
    msg = dict(role='assistant', content='File saved.')
    if 'tools' in data:
        msg = dict(role='assistant', content=None, tool_calls=[dict(
            id='local', type='function', function=dict(name='write_regex',
                arguments=json.dumps(dict(pattern='offline-protocol-check'))))])
    return dict(model=MODEL, choices=[dict(message=msg)],
                usage=dict(prompt_tokens=8, completion_tokens=4, total_tokens=12))


def bridge(proc, agent, ledger, send, prompt, row):
    messages = []
    pattern = None
    for line in proc.stdout:
        event = json.loads(line)
        if 'error' in event:
            raise ValueError('client ' + str(event['error'])[:30])
        if 'artifact' in event:
            require(event['terminal'] and event['artifact'] == pattern and ledger.counts[agent] == 2,
                    'artifact or terminal mismatch')
            row['terminal'] = True
            return pattern.encode()
        if 'system' in event and not messages:
            system = event['system']
            row.update(system_sha256=regex_log.sha(system.encode()), tools_sha256=event['tools_digest'])
            if system:
                messages.append(dict(role='system', content=system))
            messages.append(dict(role='user', content=prompt))
        elif 'receipt' in event and pattern is not None and ledger.counts[agent] == 1:
            require(event['artifact_sha256'] == regex_log.sha(json.dumps(pattern).encode()), 'file changed')
            messages.append(dict(role='tool', tool_call_id=call['id'], content=event['receipt']))
            row['tool_result'] = True
        else:
            raise ValueError('unexpected CLI request')
        result = ledger.call(agent, messages, send)
        msg = result['choices'][0]['message']
        used = ledger.rows[-1]
        reply = dict(index=ledger.counts[agent],
                     usage=dict(input_tokens=used['inputs'], output_tokens=used['outputs']))
        if msg.get('tool_calls'):
            require(pattern is None and len(msg['tool_calls']) == 1, 'unexpected extra write')
            call = msg['tool_calls'][0]
            require(call['type'] == 'function' and call['function']['name'] == 'write_regex', 'wrong tool')
            args = json.loads(call['function']['arguments'])
            require(set(args) == {'pattern'} and isinstance(args['pattern'], str)
                    and len(args['pattern'].encode()) <= 16384, 'invalid submission')
            pattern = args['pattern']
            messages.append(dict(role='assistant', content=msg.get('content'), tool_calls=[call]))
            reply.update(pattern=pattern)
        else:
            require(isinstance(msg.get('content'), str), 'missing model text')
            reply.update(text=msg['content'])
        proc.stdin.write(json.dumps(reply) + '\n')
        proc.stdin.flush()
    raise ValueError('missing delivery')


def execute(agent, image, ledger, send, prompt, row):
    return isolated_cli(agent, image, prompt, lambda proc: bridge(proc, agent['id'], ledger, send, prompt, row))


def isolated_cli(agent, image, prompt, drive, *, practice=False):
    name = 'live-eval-' + uuid.uuid4().hex
    cmd = ['docker','run','--rm','--pull=never','--name',name,'--network','none','--read-only',
           '--user','65534:65534','--tmpfs','/tmp:exec,size=512m','--tmpfs','/app:size=8m,mode=1777',
           '--cap-drop=ALL','--security-opt=no-new-privileges','--pids-limit','256',
           '--memory','2g','--cpus','2','-i','--entrypoint','python']
    for script in ('live_cli.py','preflight.py'):
        cmd.extend(['-v', str(comparison.ROOT/script)+':/runner/'+script+':ro'])
    cmd.extend([image,'-B','/runner/live_cli.py',agent['id'],agent['version']])
    env = {k:v for k,v in os.environ.items() if k not in ('DEEPSEEK_API_KEY',)}
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          encoding='utf8', env=env) as proc:
        def cancel():
            proc.kill()
            subprocess.run(['docker','rm','-f',name],capture_output=True,timeout=15,env=env)
        timer = Timer(220, cancel)
        timer.start()
        try:
            proc.stdin.write(json.dumps(dict(prompt=prompt, practice=practice))+'\n')
            proc.stdin.flush()
            artifact = drive(proc)
            require(proc.wait(timeout=10) == 0, 'CLI failed')
            return artifact
        finally:
            timer.cancel()
            if proc.poll() is None:
                cancel()
            timer.join()


def calibration(folder):
    report = json.loads((folder/'report.json').read_text(encoding='utf8'))
    require(report['status']=='calibrated' and report['revision']==regex_log.TASK['revision']
            and report['source_files']==regex_log.TASK['sha256']
            and report['image']==regex_log.IMAGE, 'calibration mismatch')
    require([regex_log.read_score(folder/s) for s in ('reference','near-miss','blank')] == [1,0,0],
            'failed controls')
    with TemporaryDirectory() as tmp:
        regex_log.prepare(regex_log.CACHE,Path(tmp),calibration=False)


def image_id():
    image = regex_log.docker('image','inspect',comparison.IMAGE,'--format','{{.Id}}')
    require(re.fullmatch('sha256:[a-f0-9]{64}',image), 'missing pinned image')
    return image


def offline(root):
    root.mkdir(parents=True)
    ledger = Ledger(root/'dry.jsonl')
    passed = []
    for agent in AGENTS:
        row = {}
        try:
            artifact = execute(agent,image_id(),ledger,mock_send,task_prompt(),row)
            require(artifact==b'offline-protocol-check','offline mismatch')
            passed.append(agent['id'])
        except Exception as exc:
            print(agent['id'], type(exc).__name__, str(exc)[:100])
        print(agent['id'],row, [r['bytes'] for r in ledger.rows if r['agent']==agent['id']])
    require(sum(ledger.counts.values())==10 and len(passed)==len(AGENTS),
            'offline check incomplete')


def save_report(root, report):
    temp = root/'summary.tmp'
    regex_log.save(temp, report)
    temp.replace(root/'report.json')


def reconciled(row):
    delta = row.get('balance_change_micro_cny')
    return (type(delta) is int and 0 <= delta <= PER_AGENT
            and row['held'] == 0 and len(row['calls']) == 2)


def evaluate(root, stage, controls):
    require(stage in ('pair','rest'), 'explicit live stage required')
    calibration(controls)
    prompt = task_prompt()
    image = image_id()
    require(stage == 'pair' or (root/'pair.jsonl').is_file(), 'pilot journal missing')
    plan = dict(model=MODEL, version=VERSION, task='regex-log', revision=regex_log.TASK['revision'],
                verifier_image=regex_log.IMAGE, cli_image=image, agents=AGENTS,
                prompt_sha256=regex_log.sha(prompt.encode()), temperature=0, thinking=False,
                per_agent_micro_cny=PER_AGENT, batch_micro_cny=BATCH, max_calls=2,
                max_output=MAX_OUTPUT, max_bytes=MAX_BYTES, max_seconds=220, tool='write_regex')
    if stage == 'pair':
        root.mkdir(parents=True, mode=0o700)
        report = dict(plan=plan, product_run=True, comparable=False, rows=[])
        agents = AGENTS[:2]
    else:
        report = json.loads((root/'report.json').read_text())
        require(report['plan']==plan and [s['id'] for s in report['rows']]==['codex','dsh']
                and all(reconciled(s) for s in report['rows']),
                'review pilot before expanding')
        validated_rows(root, report, AGENTS[:2])
        agents = AGENTS[2:]
    provider = DeepSeek()
    ledger = Ledger(root/(stage+'.jsonl'), balance=provider.balance)
    save_report(root, report)
    for agent in agents:
        provider.check()
        before = provider.balance()
        require(before >= 2*RESERVE, 'insufficient balance')
        name = agent['id']
        path = root/name
        path.mkdir()
        row = dict(agent, state='running', terminal=False, tool_result=False, score=None, calls=[])
        report['rows'].append(row)
        save_report(root, report)
        start = time.monotonic()
        ledger.deadline = start + 220
        try:
            artifact = execute(agent, image, ledger, provider.send, prompt, row)
            row['artifact_sha256'] = regex_log.sha(artifact)
            (path/'regex.txt').write_bytes(artifact)
            row['state'] = 'submitted'
        except (ValueError, KeyError, subprocess.SubprocessError, OSError, http.client.HTTPException) as exc:
            row['state'] = 'incomplete'
            row['error'] = type(exc).__name__
            print(name, 'interrupted', type(exc).__name__,flush=True)
        finally:
            row['elapsed_ms'] = round(1000*(time.monotonic()-start))
            row['held'] = ledger.held
            row['calls'] = [r for r in ledger.rows if r['agent']==name]
            row['peak_micro_cny'] = sum(r['peak_micro_cny'] for r in row['calls'])
            row['offpeak_micro_cny'] = sum(r['offpeak_micro_cny'] for r in row['calls'])
            if ledger.held:
                row['state'] = 'needs_review'
            save_report(root, report)
        time.sleep(2)
        row['balance_change_micro_cny'] = before-provider.balance()
        save_report(root, report)
        print(name, row['state'], 'calls', len(row['calls']), 'peak bound', row['peak_micro_cny'],
              'balance change',row['balance_change_micro_cny'],flush=True)
        require(reconciled(row),
                'reconciliation required')
        require(row['state']=='submitted','review incomplete CLI task')


def score(root):
    from concurrent.futures import ThreadPoolExecutor
    report = json.loads((root/'report.json').read_text())
    require(report['plan']['revision']==regex_log.TASK['revision']
            and report['plan']['verifier_image']==regex_log.IMAGE, 'verifier drift')
    with TemporaryDirectory() as tmp:
        task = regex_log.prepare(regex_log.CACHE, Path(tmp), calibration=False)
        require([row['id'] for row in report['rows']] == [a['id'] for a in AGENTS[:len(report['rows'])]],
                'unexpected agent list')

        def check(row):
            path = root/row['id']
            require(not path.is_symlink() and not (path/'regex.txt').is_symlink(), 'unexpected link')
            payload = (path/'regex.txt').read_bytes()
            require(regex_log.sha(payload)==row['artifact_sha256'], 'changed artifact')
            evidence = 'grade-'+uuid.uuid4().hex[:10]
            result = regex_log.evaluate(path,evidence,payload,None,task)
            return row,evidence,result
        targets = [r for r in report['rows'] if r['state'] in ('submitted','verification_error')]
        with ThreadPoolExecutor(max_workers=3) as pool:
            for row,evidence,result in pool.map(check,targets):
                row.update(evidence=evidence,score=result['upstream_score'],
                           state='scored' if result['status']=='scored' else 'verification_error')
                save_report(root,report)
                print(row['id'],row['state'],row['score'],flush=True)


def verified_artifact(directory, row):
    require(re.fullmatch(r'grade-[0-9a-f]{10}', row['evidence']), 'invalid evidence path')
    evidence = directory/row['evidence']
    require(not directory.is_symlink() and not evidence.is_symlink(), 'linked directory')
    for path in (directory/'regex.txt', evidence/'result.json', evidence/'reward.txt', evidence/'ctrf.json'):
        require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1,
                'missing or linked evidence')
    result = json.loads((evidence/'result.json').read_text(encoding='utf8'))
    artifact = (directory/'regex.txt').read_bytes()
    require(result['sample'] == row['evidence'] and result['status'] == 'scored'
            and regex_log.sha(artifact) == result['input_sha256'] == row['artifact_sha256']
            and type(row['score']) is int and type(result['upstream_score']) is int
            and regex_log.read_score(evidence) == result['upstream_score'] == row['score'],
            'changed grading evidence')
    return artifact


def validated_rows(root, report, agents):
    require(len(agents) == len(report['rows']), 'agent count')
    calls = []
    for stage in (('pair',) if len(agents) == 2 else ('pair','rest')):
        entries = [json.loads(s) for s in (root/(stage+'.jsonl')).read_text().splitlines()]
        require(len(entries)==(8 if stage=='pair' else 12), 'incomplete journal')
        for reservation, settled in zip(entries[::2],entries[1::2]):
            require(reservation['held']==RESERVE and settled['held']==0 and
                    all(reservation[k]==settled[k] for k in ('request_sha256','agent','call','started','bytes')),
                    'unreconciled request')
            calls.append(settled)
    rows = []
    for index, (agent, row) in enumerate(zip(agents,report['rows'])):
        require(all(row[k]==agent[k] for k in agent) and row['terminal'] and row['tool_result']
                and row['state']=='scored' and reconciled(row)
                and row['calls']==calls[index*2:index*2+2], 'incomplete agent')
        for n, call in enumerate(row['calls'],1):
            require(call['agent']==agent['id'] and call['call']==n and call['model']==MODEL
                    and 0 < call['bytes'] <= MAX_BYTES and 0 < call['inputs']
                    and 0 <= call['cached'] <= call['inputs'] <= MAX_INPUT
                    and 0 <= call['outputs'] <= MAX_OUTPUT, 'invalid call')
        artifact = verified_artifact(root/agent['id'], row)
        rows.append((agent, row, artifact))
    return rows


def public_report(root):
    """Reconcile fixed local evidence before exposing a small read-only projection."""
    import calibrate
    report = json.loads((root/'report.json').read_text())
    plan = report['plan']
    require(report['product_run'] is True and report['comparable'] is False
            and plan['model']==MODEL and plan['version']==VERSION and plan['agents']==AGENTS
            and plan['revision']==regex_log.TASK['revision'] and plan['verifier_image']==regex_log.IMAGE
            and plan['prompt_sha256']==regex_log.sha(task_prompt().encode())
            and plan['thinking'] is False and plan['temperature']==0 and plan['tool']=='write_regex'
            and len(report['rows'])==5, 'unexpected report')
    rows = []
    for agent, row, artifact in validated_rows(root, report, AGENTS):
        cmd = ['docker','run','--rm','--network','none','--pull=never','--read-only',
               '--user','65534:65534','--memory','128m','-i',calibrate.IMAGE,'python','-IB','-c',
               (comparison.ROOT/'tools/regex_diagnostics.py').read_text()]
        probes = json.loads(subprocess.check_output(cmd,input=artifact,timeout=15))
        totals = {k:sum(c[k] for c in row['calls']) for k in ('inputs','cached','outputs')}
        rows.append(dict(id=agent['id'],version=agent['version'],score=row['score'],
                         elapsed_ms=row['elapsed_ms'],calls=2,artifact_sha256=row['artifact_sha256'],
                         cost_fen_millionths=sum(map(cost_fen_millionths,row['calls'])),
                         diagnostics=probes,**totals))
    return dict(model=MODEL,version=VERSION,task='regex-log',product_run=True,comparable=False,
                started=report['rows'][0]['calls'][0]['started'],rows=rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('--live',choices=['pair','rest'])
    parser.add_argument('--controls',type=Path)
    parser.add_argument('--score',action='store_true')
    parser.add_argument('--export',action='store_true')
    args = parser.parse_args()
    require(sum([bool(args.live),args.score,args.export]) <= 1, 'pick one operation')
    if args.live:
        require(args.controls and not args.score, 'supply controls and score separately')
        evaluate(args.root,args.live,args.controls)
    elif args.score:
        score(args.root)
    elif args.export:
        summary = public_report(args.root)
        folder = comparison.ROOT/'runs/experiments'
        folder.mkdir(parents=True,exist_ok=True)
        temp = folder/('live-'+uuid.uuid4().hex+'.tmp')
        regex_log.save(temp,summary)
        temp.replace(folder/'live.json')
        regex_log.save(args.root/'summary.json',summary)
    else:
        offline(args.root)


if __name__ == '__main__':
    main()
