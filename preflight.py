"""Opt-in CLI integration check against a loopback-only synthetic Messages server."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import uuid

AGENTS = ('pi', 'opencode', 'claude')
MODEL = 'eval-fixture-v1'
PROMPT = 'Return the local evaluation marker. Do not use any tools.'
ANSWER = 'EVAL_LOCAL_OK'
TOKEN = 'local-fixture-only'
SETTINGS = ('max_tokens', 'temperature', 'top_p', 'thinking', 'tool_choice')
TERMINALS = {'pi': 'agent_settled', 'opencode': 'step_finish', 'claude': 'result'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return ''.join(b['text'] for b in content if isinstance(b, dict)
                       and b.get('type') == 'text' and isinstance(b.get('text'), str))
    return ''


def observe(body):
    messages = body.get('messages') or []
    last = messages[-1] if messages and isinstance(messages[-1], dict) else {}
    tools = body.get('tools') or []
    return dict(model_match=body.get('model') == MODEL,
                prompt_match=last.get('role') == 'user' and PROMPT == text_of(last.get('content')),
                system_digest=digest(body.get('system')), messages_digest=digest(messages),
                tool_count=len(tools), tools_digest=digest(tools),
                settings_digest={k: digest(body.get(k)) for k in SETTINGS})


def matches_plan(requests):
    return (len(requests) == 1 and requests[0]['prompt_match']
            and requests[0]['model_match'] and requests[0]['tool_count'] == 0)


def response_events():
    yield dict(type='message_start', message=dict(id='msg_fixture', type='message',
               role='assistant', content=[], model=MODEL, stop_reason=None,
               stop_sequence=None, usage=dict(input_tokens=8, output_tokens=0)))
    yield dict(type='content_block_start', index=0, content_block=dict(type='text', text=''))
    yield dict(type='content_block_delta', index=0, delta=dict(type='text_delta', text=ANSWER))
    yield dict(type='content_block_stop', index=0)
    yield dict(type='message_delta', delta=dict(stop_reason='end_turn', stop_sequence=None),
               usage=dict(output_tokens=4))
    yield dict(type='message_stop')


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        path = self.path.split('?')[0]
        if path not in ('/v1/messages', '/messages'):
            return self.send_error(404)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 2_000_000:
                return self.send_error(413)
            body = json.loads(self.rfile.read(length))
            record = observe(body)
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
            return self.send_error(400)
        self.server.requests.append(record)
        if not matches_plan(self.server.requests):
            return self.send_error(400)
        if body.get('stream'):
            mime = 'text/event-stream'
            payload = ''.join('event: ' + e['type'] + '\ndata: ' + json.dumps(e) + '\n\n'
                              for e in response_events()).encode()
        else:
            mime = 'application/json'
            msg = next(response_events())['message']
            msg.update(content=[dict(type='text', text=ANSWER)], stop_reason='end_turn')
            payload = json.dumps(msg).encode()
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def confirm(agent, raw, expected=ANSWER):
    """A zero exit alone is insufficient. Keep all untrusted event text in memory."""
    try:
        events = [json.loads(line) for line in raw.splitlines() if line.strip()]
    except (ValueError, RecursionError):
        return False
    if not events or any(not isinstance(e, dict) or e.get('type') == 'error' for e in events):
        return False
    def matches(value):
        return isinstance(value, str) and bool(value.strip()) and (expected is None or value == expected)

    last = events[-1]
    if agent == 'codex':
        return last.get('type') == 'turn.completed' and any(
            isinstance(e.get('item'), dict) and matches(e['item'].get('text')) for e in events)
    if agent == 'dsh':
        return (last.get('type') == 'final' and matches(last.get('text'))
                and isinstance(last.get('reason'), dict) and last['reason'].get('kind') == 'completed')
    if agent == 'pi':
        answers = [e['message'] for e in events if e.get('type') == 'message_end'
                   and isinstance(e.get('message'), dict) and e['message'].get('role') == 'assistant']
        return bool(answers and last.get('type') == 'agent_settled' and last.get('aborted') is False
                    and answers[-1].get('stopReason') == 'stop'
                    and matches(text_of(answers[-1].get('content'))))
    if agent == 'claude':
        return (last.get('type') == 'result' and last.get('subtype') == 'success'
                and last.get('is_error') is False and matches(last.get('result')))
    if agent == 'opencode':
        parts = [e['part'] for e in events if e.get('type') == 'text' and isinstance(e.get('part'), dict)]
        return (last.get('type') == 'step_finish' and isinstance(last.get('part'), dict)
                and last['part'].get('reason') == 'stop' and bool(parts) and matches(parts[-1].get('text')))
    return False


def environment(home):
    env = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT',
                                     'PROGRAMFILES', 'LANG') if k in os.environ}
    for key in ('HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP', 'TMPDIR',
                'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME',
                'PI_CODING_AGENT_DIR', 'CLAUDE_CONFIG_DIR'):
        env[key] = str(home)
    env.update(PI_OFFLINE='1', OPENCODE_DISABLE_AUTOUPDATE='1', OPENCODE_DISABLE_MODELS_FETCH='1',
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_TELEMETRY='1',
               HTTP_PROXY='http://127.0.0.1:1', HTTPS_PROXY='http://127.0.0.1:1',
               NO_PROXY='127.0.0.1,localhost', NO_COLOR='1')
    return env


def command(name):
    if os.name == 'nt':
        if name == 'pi':
            launcher = Path.home() / '.pi/agent/bin/pi-launcher.js'
            if launcher.is_file() and shutil.which('node'):
                return [shutil.which('node'), str(launcher)]
        else:
            package = {'opencode': '@opencode/cli', 'claude': '@anthropic-ai/claude-code'}[name]
            exe = Path(os.environ['APPDATA']) / 'npm/node_modules' / package / 'bin' / (name + '.exe')
            if exe.is_file():
                return [str(exe)]
    exe = shutil.which(name + ('.exe' if os.name == 'nt' else ''))
    if not exe:
        raise FileNotFoundError(name)
    return [exe]


def configure(agent, home, work, env, port, model=MODEL):
    url = f'http://127.0.0.1:{port}'
    if agent == 'pi':
        provider = dict(baseUrl=url, api='anthropic-messages', apiKey=TOKEN, models=[dict(id=model)])
        (home / 'models.json').write_text(json.dumps(dict(providers=dict(fixture=provider))), encoding='utf8')
        return ['--offline', '--no-session', '--no-tools', '--no-extensions', '--no-mcp', '--no-skills',
                '--no-prompt-templates', '--no-themes', '--no-context-files', '--mode', 'json',
                '--provider', 'fixture', '--model', model, '-p', PROMPT]
    if agent == 'opencode':
        provider = dict(name='Fixture', env=['FIXTURE_KEY'], package='@opencode/ai/providers/anthropic',
                        settings=dict(baseURL=url + '/v1'), models={model: dict(name=model)})
        config = dict(providers=dict(fixture=provider), model='fixture/' + model,
                      permissions=[dict(action='*', resource='*', effect='deny')])
        (work / 'opencode.jsonc').write_text(json.dumps(config), encoding='utf8')
        env['FIXTURE_KEY'] = TOKEN
        return ['run', '--standalone', '--format', 'json', '--model', 'fixture/' + model,
                '--title', 'Local preflight', PROMPT]
    env.update(ANTHROPIC_API_KEY=TOKEN, ANTHROPIC_BASE_URL=url)
    return ['--bare', '--setting-sources', '', '--strict-mcp-config', '--tools', '',
            '--no-session-persistence', '--model', model, '--output-format', 'stream-json',
            '--verbose', '-p', PROMPT]


def args_for(agent, home, work, env, port, prompt, model=MODEL):
    url = 'http://127.0.0.1:' + str(port)
    if agent == 'codex':
        env.update(CODEX_HOME=str(home), FIXTURE_KEY=TOKEN)
        (home / 'config.toml').write_text(f'''model_provider = "fixture"
model = "{model}"
[model_providers.fixture]
name = "Fixture"
base_url = "{url}/v1"
env_key = "FIXTURE_KEY"
wire_api = "responses"
''')
        # The outer non-root, read-only Docker sandbox provides filesystem and network
        # isolation. Nested bwrap cannot create namespaces with all capabilities dropped.
        return ['exec', '--skip-git-repo-check', '--json', '-c', 'sandbox_mode="danger-full-access"', prompt]
    if agent == 'dsh':
        env.update(DSH_HOME=str(home), FIXTURE_KEY=TOKEN)
        profile = home / 'profiles/headless'
        profile.mkdir(parents=True)
        (profile / 'cordis.patch.yml').write_text(f'''- id: session-title-llm
  disabled: true
- id: agent-default-model
  config:
    provider: fixture
    model: {model}
- id: llm-pi-ai
  config:
    providers:
      fixture:
        apiKeyEnv: FIXTURE_KEY
        api: anthropic-messages
        baseURL: {url}
        models:
          - id: {model}
''')
        return ['--profile', 'headless', '--json', '--permission-mode', 'workspace-write',
                '--approval-policy', 'never', prompt]
    args = configure(agent, home, work, env, port, model)
    args[-1] = prompt
    if agent == 'pi':
        i = args.index('--no-tools')
        args[i:i+1] = ['--tools', 'write']
    elif agent == 'claude':
        args[args.index('--tools') + 1] = 'Write'
        args.remove('--bare')
        args[:0] = ['--allowedTools', 'Write']
    else:
        path = work / 'opencode.jsonc'
        config = json.loads(path.read_text())
        config['permissions'].append(dict(action='edit', resource='*', effect='allow'))
        path.write_text(json.dumps(config))
    return args


def probe(agent):
    cmd = command(agent)
    with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
        home, work = Path(tmp) / 'home', Path(tmp) / 'work'
        home.mkdir()
        work.mkdir()
        env = environment(home)
        args = configure(agent, home, work, env, server.server_port)
        version = subprocess.run(cmd + ['--version'], cwd=work, env=env, stdin=subprocess.DEVNULL,
                                 capture_output=True, timeout=10)
        match = re.search(rb'\b(?:v)?(\d+\.\d+\.\d+(?:-[\w.-]+)?)', version.stdout)
        if version.returncode or not match:
            return dict(state='unknown_version')
        server.requests = []
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            proc = subprocess.run(cmd + args, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=40)
        finally:
            server.shutdown()
            thread.join()
        confirmed = confirm(agent, proc.stdout)
        requests = server.requests
        passed = proc.returncode == 0 and confirmed and matches_plan(requests)
        return dict(state='passed' if passed else 'failed', version=match[1].decode(),
                    terminal_event=TERMINALS[agent] if confirmed else None,
                    exit_code=proc.returncode, confirmed=confirmed, requests=requests,
                    calls=len(requests), stdout_digest=hashlib.sha256(proc.stdout).hexdigest())


def check():
    rows = []
    for agent in AGENTS:
        try:
            result = probe(agent)
        except FileNotFoundError:
            result = dict(state='missing')
        except subprocess.TimeoutExpired:
            result = dict(state='timeout')
        except OSError:
            result = dict(state='error')
        rows.append(dict(agent=agent, **result))
    passed = all(r['state'] == 'passed' for r in rows)
    differences = settings = None
    if passed:
        differences = [key for key in ('messages', 'system', 'tools')
                       if len({r['requests'][0][key + '_digest'] for r in rows}) > 1]
        settings = [key for key in SETTINGS
                    if len({r['requests'][0]['settings_digest'][key] for r in rows}) > 1]
        if settings:
            differences.append('settings')
    return dict(agents=rows, passed=passed, model=MODEL, protocol='messages-fixture',
                same_model_id=passed, differences=differences, differing_settings=settings, comparable=False,
                product_run=False, score=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    root = args.output or Path('runs/preflight') / uuid.uuid4().hex
    root.mkdir(parents=True)
    report = check()
    path = root / 'report.json'
    path.write_text(json.dumps(report, indent=2), encoding='utf8')
    for row in report['agents']:
        print(row['agent'], row.get('version', '-'), row['state'], 'calls:', row.get('calls', '-'))
    print('Request differences:', report['differences'], report['differing_settings'])
    print('Synthetic only. No product scores.', path)
    return 0 if report['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
