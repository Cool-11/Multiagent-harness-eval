"""Disconnected CLI process. The only remote transport is the parent's metered pipe."""
import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread

from preflight import args_for, confirm, digest, environment, text_of

TARGET = Path('/app/regex.txt')
MODEL = 'deepseek-flash'


def native_write(agent, tools, pattern):
    available = {t.get('name', '').lower(): t for t in tools}
    if agent == 'codex':
        if 'exec_command' not in available:
            raise ValueError('missing command tool')
        # No model text is interpreted as shell syntax.
        encoded = base64.b64encode(pattern.encode()).decode()
        return 'exec_command', dict(cmd="printf '%s' '" + encoded + "' | base64 -d > " + TARGET.as_posix())
    tool = available['write']
    props = tool['input_schema']['properties']
    key = next(k for k in ('file_path', 'filePath', 'path') if k in props)
    return tool['name'], {key: TARGET.as_posix(), 'content': pattern}


def output_matches(pattern):
    return (not TARGET.is_symlink() and TARGET.is_file() and TARGET.stat().st_nlink == 1
            and TARGET.stat().st_size <= 16384 and TARGET.read_bytes() == pattern.encode())


def tool_receipt(body, index=1):
    call_id = f'write_{index}'
    for item in body.get('input', []):
        if item.get('type') == 'function_call_output' and item.get('call_id') == call_id:
            if 'Process exited with code 0' in str(item.get('output', '')):
                return str(item['output'])[:1024]
    for msg in body.get('messages', []):
        for block in msg.get('content', []):
            if (isinstance(block, dict) and block.get('type') == 'tool_result'
                    and block.get('tool_use_id') == call_id and not block.get('is_error')):
                return text_of(block.get('content'))[:1024]
    raise ValueError('missing successful tool receipt')


def stream(agent, tools, reply):
    writing = 'pattern' in reply
    if writing:
        name, args = native_write(agent, tools, reply['pattern'])
    usage = reply['usage']
    index = reply['index']
    if agent == 'codex':
        if writing:
            item = dict(id=f'fc_{index}', type='function_call', call_id=f'write_{index}', status='completed',
                        name=name, arguments=json.dumps(args))
        else:
            item = dict(id='msg_1', type='message', role='assistant', status='completed',
                        content=[dict(type='output_text', text=reply['text'], annotations=[])])
        rid = 'resp_' + str(index)
        yield dict(type='response.created', response=dict(id=rid, status='in_progress'))
        yield dict(type='response.output_item.done', output_index=0, item=item)
        yield dict(type='response.completed', response=dict(
            id=rid, status='completed', output=[item],
            usage=dict(usage, total_tokens=sum(usage.values()))))
        return
    yield dict(type='message_start', message=dict(id='msg_'+str(index), type='message',
               role='assistant', content=[], model=MODEL, stop_reason=None,
               stop_sequence=None, usage=dict(input_tokens=usage['input_tokens'], output_tokens=0)))
    if writing:
        block = dict(type='tool_use', id=f'write_{index}', name=name, input={})
        delta = dict(type='input_json_delta', partial_json=json.dumps(args))
    else:
        block = dict(type='text', text='')
        delta = dict(type='text_delta', text=reply['text'])
    yield dict(type='content_block_start', index=0, content_block=block)
    yield dict(type='content_block_delta', index=0, delta=delta)
    yield dict(type='content_block_stop', index=0)
    yield dict(type='message_delta', delta=dict(stop_reason='tool_use' if writing else 'end_turn',
               stop_sequence=None), usage=dict(output_tokens=usage['output_tokens']))
    yield dict(type='message_stop')


def emit(**event):
    print(json.dumps(event), flush=True)


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        try:
            self.handle_cli()
        except Exception as exc:
            self.server.failed = True
            emit(error=type(exc).__name__)
            self.send_error(400)

    def handle_cli(self):
        s = self.server
        paths = ['/v1/responses'] if s.agent == 'codex' else ['/v1/messages', '/messages']
        size = int(self.headers.get('Content-Length', '0'))
        if s.failed or s.count >= s.limit or self.path.split('?')[0] not in paths or not 0 < size <= 2000000:
            raise ValueError('route or size')
        body = json.loads(self.rfile.read(size))
        def contains(obj):
            if isinstance(obj, list):
                return any(map(contains, obj))
            if isinstance(obj, dict):
                return any(map(contains, obj.values()))
            return isinstance(obj, str) and s.prompt in obj

        if body['model'] != MODEL or not contains(body.get('messages', body.get('input'))):
            raise ValueError('unexpected model or task')
        if s.count == 0:
            s.tools = body['tools']
            native_write(s.agent, s.tools, '')
            if s.agent == 'codex':
                system = [body.get('instructions') or '']
                for item in body['input']:
                    if item.get('role') in ('system', 'developer'):
                        system += [c.get('text','') for c in item['content'] if isinstance(c, dict)]
                system = '\n'.join(system)
            else:
                system = text_of(body.get('system'))
            emit(system=system, tools_digest=digest(s.tools))
        else:
            receipt = tool_receipt(body, s.count)
            if s.pattern is None or not output_matches(s.pattern):
                raise ValueError('file not delivered')
            emit(receipt=receipt, artifact_sha256=digest(s.pattern))
        reply = json.loads(sys.stdin.readline())
        if 'pattern' in reply:
            s.pattern = reply['pattern']
        payload = ''.join('event: '+e['type']+'\ndata: '+json.dumps(e)+'\n\n'
                          for e in stream(s.agent, s.tools, reply)).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
        s.count += 1


def terminal(agent, raw):
    return confirm(agent, raw, expected=None)


def main():
    if not Path('/.dockerenv').exists() or os.getuid() == 0 or os.listdir('/sys/class/net') != ['lo']:
        raise RuntimeError('requires isolation')
    agent, version = sys.argv[1:]
    global TARGET
    config = json.loads(sys.stdin.readline())
    prompt = config['prompt']
    practice = config.get('practice') is True
    if practice:
        TARGET = Path('/app/dates.txt')
    home, work = Path('/tmp/home'), Path('/app')
    home.mkdir()
    env = environment(home)
    ver = subprocess.check_output([agent, '--version'], env=env, cwd=work, timeout=12)
    if not re.search(rb'\bv?' + re.escape(version.encode()) + rb'(?![\w.-])', ver):
        raise ValueError('version mismatch')
    with HTTPServer(('127.0.0.1', 0), Bridge) as s:
        s.limit = 3 if practice else 2
        s.agent, s.prompt, s.failed, s.count, s.pattern = agent, prompt, False, 0, None
        args = args_for(agent, home, work, env, s.server_port, prompt, MODEL)
        Thread(target=s.serve_forever, daemon=True).start()
        proc = subprocess.run([agent, *args], env=env, cwd=work, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=200)
        s.shutdown()
        complete = not s.failed and proc.returncode == 0 and terminal(agent, proc.stdout)
        if s.count == s.limit and complete and s.pattern is not None and output_matches(s.pattern):
            emit(artifact=TARGET.read_text(), terminal=True)
        else:
            emit(error='incomplete', count=s.count, terminal=complete)


if __name__ == '__main__':
    main()
