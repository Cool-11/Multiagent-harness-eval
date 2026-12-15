"""Offline, content-free replay of Codex exec and DSH Session v4 traces."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

VERSION = "1.0"
SOURCES = ("codex-exec", "dsh-session")
CODEX_TOOLS = {"command_execution", "file_change", "mcp_tool_call", "web_search", "collab_tool_call"}
DSH_TOOLS = {"glob", "read", "pwsh", "edit", "write", "working_directory", "bash", "grep"}
DSH_META = {
    "permission/preset", "sandbox/mode", "approval/policy", "agent/inbox/spliced",
    "system/message", "request/header", "request/context", "session/title",
    "session/title-llm-request", "assistant/attempt", "job/registered", "job/settled",
    "session-log-deepseek/delivery-accepted",
}


def obj(value):
    return value if isinstance(value, dict) else {}


def millis(value):
    return value if type(value) is int and 0 <= value < 10**15 else None


def codex(event):
    kind = event.get("type")
    if kind in ("thread.started", "turn.started", "turn.completed", "turn.failed", "error"):
        return kind, None, None, "failed" if kind in ("error", "turn.failed") else None
    if kind not in ("item.started", "item.completed", "item.updated"):
        return None
    item = obj(event.get("item"))
    tool = item.get("type")
    if tool in ("agent_message", "reasoning", "todo_list", "error"):
        return tool, None, None, "failed" if tool == "error" else None
    if not isinstance(tool, str) or tool not in CODEX_TOOLS:
        return None
    if kind != "item.completed":
        return ("tool.start" if kind == "item.started" else "tool.update"), item.get("id"), tool, "unknown"
    status, code = item.get("status"), item.get("exit_code")
    result = "unknown"
    if status == "failed" or (type(code) is int and code != 0):
        result = "failed"
    elif status == "completed" and (tool != "command_execution" or type(code) is int):
        result = "success"
    return "tool.end", item.get("id"), tool, result


def dsh(event):
    kind = event.get("type")
    if kind in ("session", "turn/start", "turn/end", "step/start", "step/end",
                "assistant/message", "user/message"):
        return kind, None, None, None
    if isinstance(kind, str) and kind in DSH_META:
        return "metadata", None, None, None
    data = obj(event.get("data"))
    if kind == "tool/call":
        name = data.get("name")
        tool = name if isinstance(name, str) and name in DSH_TOOLS else "other"
        return "tool.start", data.get("callId"), tool, "unknown"
    if kind == "tool/result":
        msg = obj(data.get("message"))
        key = msg.get("toolCallId") or obj(msg.get("source")).get("callId")
        error = msg.get("isError")
        status = ("failed" if error else "success") if type(error) is bool else "unknown"
        return "tool.end", key, None, status
    return None


def parse(raw: bytes, source: str) -> dict:
    if source not in SOURCES:
        raise ValueError("不支持的格式")
    digest = hashlib.sha256(raw).hexdigest()
    events, diagnostics = [], []
    ids, pending = {}, {}
    session = 0
    is_dsh = source == "dsh-session"

    def issue(line, code):
        diagnostics.append({"source_line": line, "code": code})

    for line, data in enumerate(raw.splitlines(), 1):
        try:
            record = json.loads(data.decode("utf-8-sig"))
        except (ValueError, RecursionError):
            issue(line, "invalid_json")
            continue
        if not isinstance(record, dict):
            issue(line, "invalid_record")
            continue
        kind = record.get("type")
        if is_dsh and kind == "session":
            if record.get("version") != 4:
                raise ValueError(f"第 {line} 行的 Session 版本不受支持")
            session += 1
        elif is_dsh and not session:
            issue(line, "missing_session_header")
            continue
        elif not is_dsh and kind == "thread.started":
            session += 1
        decoded = dsh(record) if is_dsh else codex(record)
        if decoded is None:
            issue(line, "unknown_event")
            continue
        action, ident, tool, status = decoded
        timestamp = millis(record.get("time" if is_dsh else "timestamp"))
        row = dict(seq=len(events) + 1, source_line=line, kind=action, call_id=None,
                   tool=tool, status=status, timestamp=timestamp, duration_ms=None, start_line=None)
        events.append(row)
        if not action.startswith("tool."):
            continue
        if not isinstance(ident, str) or not ident:
            issue(line, "missing_call_id")
            continue
        key = (session, ident)
        row["call_id"] = ids.setdefault(key, f"call-{len(ids) + 1}")
        if action == "tool.start":
            if key in pending:
                issue(line, "ambiguous_start")
                pending[key] = None
            else:
                pending[key] = row
        elif action == "tool.update":
            if not pending.get(key):
                issue(line, "unmatched_update")
        elif action == "tool.end":
            start = pending.pop(key, None)
            if not start or (tool and start["tool"] != tool):
                issue(line, "unmatched_result")
                continue
            row["tool"] = start["tool"]
            row["start_line"] = start["source_line"]
            if status == "unknown":
                issue(line, "missing_outcome")
            t0 = start["timestamp"]
            if t0 is not None and timestamp is not None:
                if timestamp < t0:
                    issue(line, "reversed_time")
                else:
                    row["duration_ms"] = timestamp - t0
    for start in pending.values():
        if start:
            issue(start["source_line"], "missing_result")
    if not events or all(row["kind"] in ("metadata", "session", "thread.started") for row in events):
        reason = diagnostics[0]["code"] if diagnostics else "empty_input"
        raise ValueError(f"没有可用事件，首个原因 {reason}")
    return dict(replay_id=f"{source}-{digest[:16]}", source_format=source, source_sha256=digest,
                parser_version=VERSION, events=events, diagnostics=diagnostics)


def render(report):
    issues = report["diagnostics"]
    lines = [
        "# 离线执行时间线", "",
        f"格式 {report['source_format']} · 解析版本 {report['parser_version']} · "
        f"{len(report['events'])} 个可见事件 · " + ("记录不完整" if issues else "未发现解析异常"),
        "", f"SHA-256 \x60{report['source_sha256']}\x60", "",
        "行号对应解压后的 JSONL。缺失耗时留空，工具状态不代表任务得分。", "",
        "| 源行 | 事件 | 调用 | 工具 | 状态 | 起始行 | 耗时 ms |",
        "| ---: | --- | --- | --- | --- | ---: | ---: |",
    ]
    for event in report["events"]:
        fields = ("source_line", "kind", "call_id", "tool", "status", "start_line", "duration_ms")
        lines.append("| " + " | ".join(str(event[k]) if event[k] is not None else "" for k in fields) + " |")
    if issues:
        lines += ["", "## 证据缺口", ""]
        lines.extend(f"- 第 {d['source_line']} 行 · {d['code']}" for d in issues)
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("format", choices=SOURCES)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path, help="New report directory")
    args = parser.parse_args()
    try:
        result = parse(args.input.read_bytes(), args.format)
        args.output.mkdir(parents=True, exist_ok=False)
        (args.output / "timeline.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        (args.output / "timeline.md").write_text(render(result), encoding="utf8")
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    except FileExistsError:
        print("输出目录已存在，请指定新目录。", file=sys.stderr)
        return 2
    except OSError:
        print("输入读取或报告写入失败，请检查路径和权限。", file=sys.stderr)
        return 2
    print(f"events={len(result['events'])} diagnostics={len(result['diagnostics'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
