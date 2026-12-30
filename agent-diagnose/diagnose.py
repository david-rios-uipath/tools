#!/usr/bin/env python3
"""Local retrospective for Flow coding-agent sessions."""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import webbrowser
from datetime import UTC
from pathlib import Path

from analysis import call_breakdown, inspect_turn, operation_spans, summarize, wait_gaps
from history import discover, load
from render import render, render_summary

STATE = (
    Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    / "agent-diagnose"
)


def traces():
    groups = []
    for folder in sorted(STATE.glob("*/")):
        events = []
        for path in sorted(folder.glob("events*.jsonl")):
            with path.open(errors="replace") as stream:
                for line, raw in enumerate(stream, 1):
                    try:
                        event = json.loads(raw)
                    except ValueError:
                        continue  # Concurrent writer or interrupted session.
                    if (
                        isinstance(event, dict)
                        and isinstance(event.get("kind"), str)
                        and isinstance(event.get("timestamp"), (int, float))
                    ):
                        events.append({**event, "source": str(path), "line": line})
        if events:
            groups.append(
                sorted(events, key=lambda e: (e["timestamp"], e["source"], e["line"]))
            )
    return groups


def command_label(call):
    command = call.get("command") or ""
    if not command or call["name"] not in (
        "Bash",
        "functions.exec_command",
        "exec_command",
        "local_shell_call",
    ):
        return call["name"]
    operations = re.findall(
        r"\buip\s+(maestro\s+flow\s+[\w-]+|agent\s+[\w-]+|maestro\s+registry\s+[\w-]+)",
        command,
    )
    if operations:
        return " → ".join("uip " + op for op in operations)
    # Leave full commands and console output in the original provider file.
    word = re.match(r"\s*([\w./-]+)", command)
    return f"{call['name']} · {word[1]}" if word else call["name"]


def make_report(session, groups):
    turns = session["turns"]
    # A restored session can share a cwd with an unrelated recording. Require
    # provider identity and intersecting recorded times as well as the path.
    matching = []
    for group in groups:
        same_workspace = any(
            e.get("kind") == "bridge.start"
            and e.get("agent") == session["provider"]
            and e.get("cwd") == session.get("cwd")
            for e in group
        )
        overlaps = any(
            t["start"] is not None
            and t["start"] <= group[-1]["timestamp"]
            and group[0]["timestamp"]
            <= (
                t["end"]
                or max(
                    [t["start"]]
                    + [c["end"] for c in t["calls"] if c["end"] is not None]
                )
            )
            for t in turns
        )
        if same_workspace and overlaps:
            matching.append(group)
    if len(matching) > 1:
        matching = []  # No provider session ID on the wire to resolve ambiguity.
    events = [e for group in matching for e in group]
    turns = []
    used = set()
    for index, turn in enumerate(session["turns"]):
        start, end = turn.get("start"), turn.get("end")
        next_start = next(
            (
                t["start"]
                for t in session["turns"][index + 1 :]
                if t["start"] is not None
            ),
            None,
        )
        associated = [
            e
            for e in events
            if (next_start is None or e["timestamp"] < next_start)
            and start is not None
            and start <= e["timestamp"]
            and (end is None or e["timestamp"] <= end)
        ]
        used.update(id(e) for e in associated)
        findings = inspect_turn(turn)
        findings.extend(trace_findings(associated))
        calls = []
        spans = operation_spans(associated)
        for call in turn["calls"]:
            result = call.get("result", "") or ""
            codes = re.findall(r'"(?:ErrorCode|Code)"\s*:\s*"([\w.-]+)"', result)
            calls.append(
                {
                    k: call.get(k)
                    for k in (
                        "id",
                        "name",
                        "start",
                        "end",
                        "line",
                        "result_line",
                        "is_error",
                    )
                }
                | {
                    "operation": command_label(call),
                    "codes": list(dict.fromkeys(codes)),
                    "breakdown": call_breakdown(call, spans),
                }
            )
        turns.append(
            {
                **turn,
                "findings": findings,
                "events": associated,
                "calls": calls,
                "operation_spans": spans,
                "gaps": wait_gaps(turn),
            }
        )
    versions = {
        k: sorted({str(e[k]) for e in events if e.get(k)})
        for k in ("sdkVersion", "cliVersion", "editorVersion", "version")
    }
    return {
        **session,
        "versions": {k: v for k, v in versions.items() if v},
        "turns": turns,
        "coverage": (
            "editor probe + bridge trace"
            if any(e.get("editorTrace") for e in events)
            else "bridge trace"
            if any(e.get("wireCapture") for e in events)
            else "partial trace"
            if events
            else "transcript only"
        ),
        "session_events": [e for e in events if id(e) not in used],
    }


def trace_findings(events):
    findings = []
    observed = {}

    def add(rule, message, *evidence):
        findings.append(
            {
                "rule": rule,
                "message": message,
                "trace": list(evidence),
                "lines": [],
                "window": None,
            }
        )

    for event in events:
        kind = event["kind"]
        if kind == "bridge.capture_gap":
            add(
                "Trace coverage gap",
                "The relay could not decode part of the exchange.",
                event,
            )
        if kind == "end" and event.get("exitCode"):
            add(
                "SDK command failed"
                if event.get("component") == "sdk"
                else "CLI command failed",
                f"{event.get('operation', 'uip')} exited with status {event['exitCode']}.",
                event,
            )
        for row in event.get("fields", []):
            field = row.get("field")
            node = row.get("nodeId")
            label = f"{field} on node {node[:8]}" if node else str(field)
            if kind == "editor.merge" and event.get("evidence") == "wire-clash":
                add(
                    "Editor merge kept its value",
                    f"The editor reported a conflict at {label}. The write response identifies the selected value.",
                    event,
                )
            elif kind == "ui.gesture":
                add(
                    "Input in the canvas prompt editor",
                    f"The browser recorded a trusted input event at {label}. Persistence of that edit is a separate operation.",
                    event,
                )
            # The same response can carry a buffered gesture or poll; operationId
            # identifies its carrier. Only direct before/after observations name a writer.
            if (
                kind in ("editor.reload", "editor.merge")
                and event.get("evidence") == "editor-probe"
            ):
                before, after = row.get("before"), row.get("after")
                if before == after:
                    continue
                previous = observed.setdefault((node, field), {})
                if kind == "editor.reload":
                    add(
                        "Editor reload changed a field",
                        f"{event.get('sourceType')} changed {label} in the open editor.",
                        event,
                    )
                if after is not None and after in previous:
                    add(
                        "Field returned to an earlier value",
                        f"{event.get('sourceType')} restored a previously observed value at {label}.",
                        previous[after],
                        event,
                    )
                if before is not None:
                    previous[before] = event
                if after is not None:
                    previous[after] = event
    return findings


def catalog():
    reports = {}
    for path in discover():
        try:
            report = load(path)
        except (ValueError, OSError) as exc:
            print(f"{path}: {exc}", file=sys.stderr)
            continue
        # Keep the most complete copy when both archived and active history exist.
        key = report["provider"], report["id"]
        if key not in reports or len(report["turns"]) > len(reports[key]["turns"]):
            reports[key] = report
    return sorted(
        reports.values(),
        key=lambda r: max((t.get("start") or 0 for t in r["turns"]), default=0),
        reverse=True,
    )


def report_path(report):
    folder = STATE / "reports"
    name = hashlib.sha256(str(report["path"]).encode()).hexdigest()[:16]
    return folder / (name + ".html")


def publish_local(path, content, open_browser=False):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf8", dir=path.parent, delete=False
    ) as handle:
        handle.write(content)
    os.replace(handle.name, path)
    if open_browser:
        webbrowser.open(path.as_uri())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="verb", required=True)
    for name in ("list", "show", "summary", "evidence"):
        cmd = commands.add_parser(name)
        cmd.add_argument(
            "--json", action="store_true", help="write structured data to stdout"
        )
        if name == "evidence":
            cmd.add_argument("session")
            cmd.add_argument("line", type=int, help="call or result line from a report")
        if name == "summary":
            cmd.add_argument(
                "--html",
                action="store_true",
                help="write a linked local summary and per-session reports",
            )
        if name == "show":
            cmd.add_argument("session", help="session ID or transcript path")
            cmd.add_argument("--no-open", action="store_true")
            cmd.add_argument("--output", type=Path, help="HTML output path")
    capture = commands.add_parser(
        "record", help="run a paired local bridge with opt-in diagnostics"
    )
    capture.add_argument("code", help="pairing code from the open editor")
    capture.add_argument("--agent", choices=("claude", "codex"))
    capture.add_argument(
        "--port", type=int, default=47613, help="editor-facing loopback port"
    )
    capture.add_argument(
        "--bench",
        type=Path,
        help="JSON list of {tool, args}: call these page tools in order with a scripted agent, no model",
    )
    bench = commands.add_parser(
        "bench", help="web UI to compare uip CLI versions with repeated agent runs"
    )
    bench.add_argument("--port", type=int, default=47700)
    bench.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    if args.verb == "bench":
        from bench.server import serve

        try:
            serve(args.port, open_browser=not args.no_open)
        except OSError as exc:
            parser.exit(1, f"{exc}\n")
        return
    if args.verb == "record":
        from record import record

        try:
            sys.exit(record(args, STATE))
        except (ValueError, OSError, RuntimeError) as exc:
            parser.exit(1, f"{exc}\n")
        except KeyboardInterrupt:
            parser.exit(130)
    groups = traces()
    if args.verb in ("show", "evidence"):
        path = Path(args.session).expanduser()
        if path.is_file():
            session = load(path)
        else:
            matches = [r for r in catalog() if r["id"].startswith(args.session)]
            if len(matches) != 1:
                parser.error(
                    "specify a transcript path or a unique session ID from list"
                )
            session = matches[0]
        if args.verb == "evidence":
            for t in session["turns"]:
                for call in t["calls"]:
                    if args.line in (call["line"], call["result_line"]):
                        print(
                            json.dumps(call, ensure_ascii=False, indent=2)
                            if args.json
                            else f"{call['name']} at line {call['line']}\n{call['command']}\n\nResult at line {call['result_line']}\n{call['result']}"
                        )
                        return
            parser.error("line does not identify a tool call or result")
        report = make_report(session, groups)
        if args.json:
            print(json.dumps(report, ensure_ascii=False))
            return
        path = (
            args.output.expanduser().resolve() if args.output else report_path(report)
        )
        publish_local(path, render(report), not args.no_open)
        print(path)
        return
    reports = [make_report(r, groups) for r in catalog()]
    if args.verb == "list":
        from datetime import datetime

        data = []
        for r in reports:
            stamp = min(
                (t["start"] for t in r["turns"] if t["start"] is not None), default=None
            )
            date = (
                datetime.fromtimestamp(stamp / 1000, UTC).isoformat()
                if stamp is not None
                else "unknown"
            )
            data.append(
                {k: r[k] for k in ("id", "provider", "cwd", "coverage")}
                | {"date": date, "turns": len(r["turns"])}
            )
        if not args.json:
            for row in data:
                print(
                    f"{row['date']}  {row['provider']}  {row['id']}  {row['turns']} turns  {row['coverage']}  {row['cwd']}"
                )
            return
    else:
        data = summarize(reports)
        if args.html:
            for r in reports:
                publish_local(report_path(r), render(r))
            index = STATE / "reports" / "summary.html"
            links = {r["path"]: report_path(r).name for r in reports}
            publish_local(index, render_summary(data, links))
            if not args.json:
                print(index)
                return
        if not args.json:
            print(
                f"{data['sessions']} sessions · {data['turns']} turns · {data['turns_with_trace_events']} turns with trace events"
            )
            for finding in data["findings"]:
                timing = (
                    f"{finding['observed_ms'] / 1000:.1f}s observed"
                    if finding["observed_ms"]
                    else "unmeasured"
                )
                print(f"{finding['turns']:>3} turns  {timing:>15}  {finding['rule']}")
                for example in finding["examples"][:3]:
                    print(f"    {example['session']} · turn {example['turn']}")
            return
    print(json.dumps(data, ensure_ascii=False))


if __name__ == "__main__":
    main()
