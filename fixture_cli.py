"""Container-only fixed-response endpoint. No model client or host credentials."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from http.server import HTTPServer
from threading import Thread

from preflight import (ANSWER, MODEL, Fixture, args_for, confirm, digest, environment,
                       observe, response_events)

PATTERN = r'(?<=IP )\d{4}-\d{2}-\d{2}'
CALL = 'write_1'


def delivered(body):
    for item in body.get('input', []):
        if item.get('type') in ('function_call_output', 'custom_tool_call_output') and item.get('call_id') == CALL:
            return 'Process exited with code 0' in str(item.get('output', ''))
    for msg in body.get('messages', []):
        for block in msg.get('content', []):
            if (isinstance(block, dict) and block.get('type') == 'tool_result'
                    and block.get('tool_use_id') == CALL and not block.get('is_error')):
                return True
    return False


def snapshot(path):
    if path.is_symlink() or not path.is_file():
        return None
    stat = path.stat()
    if stat.st_nlink != 1 or stat.st_size > 1024:
        return None
    return path.read_text()


def submission(path, original):
    # The tool reply and the final exit must describe the same artifact.
    return original if original is not None and snapshot(path) == original else None


def responses(body, final):
    if final:
        item = dict(id='msg_1', type='message', role='assistant', status='completed',
                    content=[dict(type='output_text', text=ANSWER, annotations=[])])
    else:
        tools = {t['name']: t for t in body['tools'] if 'name' in t}
        item = dict(id='fc_1', type='function_call', call_id=CALL, status='completed')
        if 'apply_patch' in tools and tools['apply_patch']['type'] == 'custom':
            patch = '*** Begin Patch\n*** Add File: regex.txt\n+' + PATTERN + '\n*** End Patch'
            item.update(type='custom_tool_call', name='apply_patch', input=patch)
        else:
            item.update(name='exec_command', arguments=json.dumps(
                dict(cmd="printf '%s' '" + PATTERN + "' > regex.txt")))
    rid = 'resp_2' if final else 'resp_1'
    yield dict(type='response.created', response=dict(id=rid, status='in_progress'))
    yield dict(type='response.output_item.done', output_index=0, item=item)
    yield dict(type='response.completed', response=dict(id=rid, status='completed', output=[item],
               usage=dict(input_tokens=8, output_tokens=4, total_tokens=12)))


def messages(body, final):
    events = list(response_events())
    if not final:
        tools = {t['name'].lower(): t for t in body['tools']}
        tool = tools['write']
        props = tool['input_schema']['properties']
        key = next(k for k in ('file_path', 'filePath', 'path') if k in props)
        args = {key: '/tmp/work/regex.txt', 'content': PATTERN}
        events[1]['content_block'] = dict(type='tool_use', id=CALL, name=tool['name'], input={})
        events[2]['delta'] = dict(type='input_json_delta', partial_json=json.dumps(args))
        events[4]['delta']['stop_reason'] = 'tool_use'
    return events


def emit(**data):
    print(json.dumps(data), flush=True)


class Gateway(Fixture):
    def do_POST(self):
        server = self.server
        path = self.path.split('?')[0]
        codex = server.agent == 'codex'
        if path not in (('/v1/responses',) if codex else ('/v1/messages', '/messages')):
            return self.send_error(404)
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= 2000000:
            return self.send_error(413)
        body = json.loads(self.rfile.read(length))
        final = server.count == 1
        if (body.get('model') != MODEL or server.count >= 2
                or (final and not delivered(body))
                or (not final and server.prompt not in json.dumps(body))):
            server.invalid = True
            return self.send_error(400)
        info = observe(body)
        if final:
            server.snapshot = snapshot(Path('/tmp/work/regex.txt'))
            emit(tool_result=True)
        system = info['system_digest'] if not codex else digest(body.get('instructions'))
        emit(request=dict(system=system, tools=info['tools_digest'], **info['settings_digest']))
        if sys.stdin.readline().strip() != 'ok':
            return self.send_error(400)
        events = responses(body, final) if codex else messages(body, final)
        payload = ''.join('event: ' + e['type'] + '\ndata: ' + json.dumps(e) + '\n\n'
                          for e in events).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
        server.count += 1
        emit(settled=True)


success = confirm


def main():
    if not Path('/.dockerenv').exists() or os.getuid() == 0 or os.listdir('/sys/class/net') != ['lo']:
        raise RuntimeError('Requires a non-root, disconnected container')
    agent, version, prompt = sys.argv[1:]
    home, work = Path('/tmp/home'), Path('/tmp/work')
    home.mkdir()
    work.mkdir()
    env = environment(home)
    version_out = subprocess.check_output([agent, '--version'], env=env, cwd=work, timeout=12)
    if not re.search(rb'\bv?' + re.escape(version.encode()) + rb'(?![\w.-])', version_out):
        raise ValueError('version mismatch')
    with HTTPServer(('127.0.0.1', 0), Gateway) as server:
        server.agent, server.prompt, server.count, server.invalid = agent, prompt, 0, False
        server.snapshot = None
        args = args_for(agent, home, work, env, server.server_port, prompt)
        Thread(target=server.serve_forever, daemon=True).start()
        proc = subprocess.run([agent, *args], env=env, cwd=work, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=43)
        server.shutdown()
        if not server.invalid and server.count == 2 and not proc.returncode and success(agent, proc.stdout):
            artifact = submission(work / 'regex.txt', server.snapshot)
            if artifact is not None:
                emit(artifact=artifact, terminal=True)


if __name__ == '__main__':
    try:
        main()
    except subprocess.TimeoutExpired:
        emit(timeout=True)
