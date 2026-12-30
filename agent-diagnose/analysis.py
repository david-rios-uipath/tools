"""Evidence-based findings. Durations cover observed intervals, never projected savings."""

import re
from collections import Counter, defaultdict
from pathlib import Path


def union_ms(windows):
    total = 0
    last = float("-inf")
    for start, end in sorted(
        (a, b) for a, b in windows if a is not None and b is not None and b >= a
    ):
        total += max(0, end - max(start, last))
        last = max(last, end)
    return total


def inspect_turn(turn):
    calls = turn["calls"]
    findings = []
    pending = {}
    reads = {}
    failed = {}
    omitted = {}
    alternate = {}

    def add(rule, message, *evidence, window=None):
        findings.append(
            {
                "rule": rule,
                "message": message,
                "lines": [c.get("result_line") or c["line"] for c in evidence],
                "window": window,
            }
        )
        return findings[-1]

    for call in calls:
        result = call.get("result") or ""
        command = call.get("command") or ""
        key = (call["name"], command)
        if key in failed:
            previous = failed.pop(key)
            add(
                "Tool call retried after a failure",
                "The agent repeated the same tool input after an explicit tool error.",
                previous,
                call,
                window=[previous["start"], call["end"]],
            )
        if call.get("is_error") and command:
            failed[key] = call
        original = re.search(r'--original\s+["\']?([^\s"\';|&]+\.flow)\b', command)
        original = original[1] if original else None
        if "uip maestro flow merge" in command:
            if re.search(
                r'"Code"\s*:\s*"MERGE_ORIGINAL_CHANGED"|^flow-merge: .* changed since .* was decompiled',
                result,
                re.MULTILINE,
            ):
                item = add(
                    "Stale merge baseline",
                    "The builder refused a merge after the decompiled source stopped matching its original. The writer is unknown.",
                    call,
                )
                pending.setdefault(original, (call, item))
            wrote = re.search(
                r"^flow-merge: wrote (.+?\.flow) \(\d+ nodes", result, re.MULTILINE
            )
            if wrote and original:
                if original in pending:
                    previous, item = pending.pop(original)
                    item["lines"].append(call.get("result_line") or call["line"])
                    item["window"] = [previous["start"], call["end"]]
                    item["message"] += (
                        " The interval ends at the next successful merge of that original."
                    )
                wrote_original = Path(wrote[1]) == Path(original)
                if wrote_original and original in alternate:
                    previous, item = alternate.pop(original)
                    item["lines"].append(call.get("result_line") or call["line"])
                    item["message"] += " A later merge wrote directly to the original."
                    item["window"] = [previous["start"], call["end"]]
                if (
                    wrote_original
                    and original in omitted
                    and "carried the agent.json edit" in result
                ):
                    previous, item = omitted.pop(original)
                    item["lines"].append(call.get("result_line") or call["line"])
                    item["window"] = [previous["start"], call["end"]]
                    item["message"] += (
                        " A later merge explicitly carried a companion edit into the original flow."
                    )
                if not wrote_original:
                    item = add(
                        "Alternate merge destination",
                        f"The merge wrote {wrote[1]}. Its original was {original}.",
                        call,
                    )
                    alternate.setdefault(original, (call, item))
            if "The change is NOT carried" in result:
                item = add(
                    "Companion edit omitted",
                    "The merge reported that it kept the original agent.json.",
                    call,
                )
                if original:
                    omitted.setdefault(original, (call, item))
        if call["name"].endswith("list-issues") and "changed the same values" in result:
            fields = sorted(set(re.findall(r"nodes\[[\w.-]+\]\.inputs\.\w+", result)))
            add(
                "Conflicting field writes",
                "The bridge delivered a conflict note. Editor-side values won at "
                + (", ".join(fields) or "the reported paths")
                + ". The initiating writer is unknown from this note.",
                call,
            )
        if (
            "uip agent init" in command
            and "Failed to initialize inline agent" in result
        ):
            add(
                "Inline agent initialization failed",
                "The CLI reported a failed initialization in this shell call.",
                call,
            )
        # Restrict this rule to plain file reads with complete matching results.
        if (
            re.fullmatch(r"cat\s+[\w./-]+", command.strip())
            and call.get("result_line")
            and result
            and not call.get("is_error")
        ):
            key = command.strip(), result
            if key in reads:
                add(
                    "Repeated identical read",
                    "The same file read returned identical output. This is a candidate for review.",
                    reads[key],
                    call,
                )
            reads[key] = call

    return findings


def summarize(reports):
    counts = defaultdict(Counter)
    examples = defaultdict(list)
    total_turns = traced_turns = 0
    recovery = 0
    for report in reports:
        for i, turn in enumerate(report["turns"], 1):
            total_turns += 1
            traced_turns += bool(turn.get("events"))
            windows = defaultdict(list)
            for finding in turn["findings"]:
                rule = finding["rule"]
                windows[rule]
                if finding.get("window"):
                    windows[rule].append(finding["window"])
            recovery += union_ms([w for group in windows.values() for w in group])
            for rule, spans in windows.items():
                counts[rule]["turns"] += 1
                counts[rule]["observed_ms"] += union_ms(spans)
                examples[rule].append(
                    {
                        "session": report["id"],
                        "turn": i,
                        "path": report["path"],
                        "versions": report.get("versions", {}),
                        "agent_version": report.get("agentVersion"),
                    }
                )
    return {
        "sessions": len(reports),
        "turns": total_turns,
        "turns_with_trace_events": traced_turns,
        "recovery_ms": recovery,
        "findings": [
            dict(rule=k, **v, examples=examples[k])
            for k, v in sorted(
                counts.items(),
                key=lambda row: (-row[1]["turns"], -row[1]["observed_ms"], row[0]),
            )
        ],
    }


def operation_spans(events):
    """Only an explicit matching ID joins records; nested spans keep inclusive time."""
    opened = {}
    spans = []
    for event in events:
        key = event.get("operationId")
        if not key:
            continue
        if event["kind"] == "start" or event.get("phase") == "start":
            opened[key] = event
        elif event["kind"] == "end" or event.get("phase") in ("success", "failure"):
            first = opened.pop(key, None)
            if first:
                spans.append(
                    {
                        "operation": first.get("operation") or first["kind"],
                        "component": first.get("component", "bridge"),
                        "duration_ms": event["timestamp"] - first["timestamp"],
                        "id": key,
                        "parent": first.get("parentOperationId"),
                        "evidence": [first, event],
                    }
                )
    return sorted(spans, key=lambda s: (-s["duration_ms"], s["id"]))


def wait_gaps(turn):
    """Elapsed transcript gaps between observed calls. Each millisecond counted once."""
    start, end = turn.get("start"), turn.get("end")
    if start is None or end is None:
        return []
    cursor = start
    gaps = []
    for a, b in sorted(
        (c["start"], c["end"])
        for c in turn["calls"]
        if c["start"] is not None and c["end"] is not None and c["end"] >= c["start"]
    ):
        if a > cursor:
            gaps.append([cursor, min(a, end)])
        cursor = max(cursor, b)
        if cursor >= end:
            break
    if cursor < end:
        gaps.append([cursor, end])
    return sorted(gaps, key=lambda g: g[0] - g[1])


def call_breakdown(call, spans):
    """Where one page-tool call's time went: the wire span inside the transcript's interval, and the page's spans inside that."""
    start, end = call.get("start"), call.get("end")
    name = (call.get("name") or "").rsplit("__", 1)[-1].rsplit(".", 1)[-1]
    if start is None or end is None:
        return None

    def window(span):
        first, last = span["evidence"]
        return first["timestamp"], last["timestamp"]

    wire = next(
        (
            s
            for s in sorted(spans, key=lambda s: window(s)[0])
            if s["component"] == "wire"
            and s["operation"] == name
            and not s.get("claimed")
            and start <= window(s)[0]
            and window(s)[1] <= end
        ),
        None,
    )
    if not wire:
        return None
    wire["claimed"] = True
    a, b = window(wire)
    inside = [
        s
        for s in spans
        if s["component"] == "page" and a <= window(s)[0] and window(s)[1] <= b
    ]
    page = next((s for s in inside if s["operation"] == name), None)
    return {
        "before_wire_ms": a - start,
        "wire_ms": b - a,
        "after_wire_ms": end - b,
        "page_ms": page["duration_ms"] if page else None,
        "hidden": any(s["evidence"][0].get("hidden") for s in inside),
        "steps": [
            {"operation": s["operation"], "duration_ms": s["duration_ms"]}
            for s in sorted(inside, key=lambda s: window(s)[0])
            if s is not page
        ],
    }
