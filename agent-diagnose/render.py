"""A self-contained local HTML timeline. Escape every transcript-derived string."""

import html
import json
from pathlib import Path


def esc(value):
    return html.escape(str(value), quote=True)


def seconds(ms):
    return "unknown" if ms is None else f"{ms / 1000:.2f} s"


def evidence(events):
    if not events:
        return ""
    return (
        "<pre>"
        + esc("\n".join(json.dumps(e, ensure_ascii=False) for e in events))
        + "</pre>"
    )


def breakdown(call):
    b = call.get("breakdown")
    if not b:
        return ""
    parts = [
        f"{seconds(b['before_wire_ms'])} in the CLI before the page",
        f"{seconds(b['wire_ms'])} on the wire",
    ]
    if b["page_ms"] is not None:
        parts.append(f"{seconds(b['page_ms'])} in the page's tool")
    parts.extend(f"{s['operation']} {seconds(s['duration_ms'])}" for s in b["steps"])
    parts.append(f"{seconds(b['after_wire_ms'])} after")
    if b["hidden"]:
        parts.append("tab in the background")
    return "<br><small>" + esc(" · ".join(parts)) + "</small>"


def render(report):
    path = Path(report["path"]).resolve()
    title = f"{report['provider']} session"
    parts = [
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font:16px/1.55 system-ui;color:#172c35;background:#f7f9fa;max-width:66rem;margin:2rem auto;padding:0 1rem}h1,h2,h3{line-height:1.25}h1{margin-bottom:.25rem}small{color:#45606c}article{background:white;border:1px solid #c6d3d9;border-radius:.5rem;padding:1.4rem;margin:1.2rem 0}table{width:100%;text-align:left;border-collapse:collapse}td,th{vertical-align:top;border-bottom:1px solid #ddd;padding:.45rem}details{margin:.6rem 0}summary{cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.8rem}a{color:#005977}progress{width:7rem;accent-color:#237b74} code{overflow-wrap:anywhere}</style>""",
        "<title>" + esc(title) + "</title><h1>" + esc(title) + "</h1>",
        f'<code>{esc(report["id"])}</code> · {esc(report["coverage"])} · <a href="{esc(path.as_uri())}">Source transcript</a>',
    ]
    indexed = sorted(
        enumerate(report["turns"], 1), key=lambda pair: -(pair[1]["duration_ms"] or 0)
    )
    for index, turn in indexed:
        duration, busy = turn["duration_ms"], turn["tool_ms"]
        parts.extend(
            [
                f'<article id="turn-{index}"><small>Turn {index}</small><h2>{esc(turn["prompt"])}</h2>',
                f"<b>{seconds(duration)}</b> elapsed · {len(turn['calls'])} tool calls · {seconds(busy)} in observed tool intervals",
            ]
        )
        if duration is not None:
            parts.append(
                f" · {seconds(max(0, duration - busy))} outside observed intervals"
            )
        timings = turn.get("provider_timings", {})
        labels = {
            "toolInputStreamMs": "Streaming tool inputs",
            "thinkingDurationMs": "Model thinking",
        }
        if timings:
            parts.append(
                "<details open><summary>Provider-reported timing</summary><ul>"
            )
            for name, metric in timings.items():
                parts.append(
                    f"<li>{esc(labels.get(name, name))}: <b>{seconds(metric['total_ms'])}</b> across {len(metric['lines'])} records.</li>"
                )
            parts.append(
                "</ul><small>Block durations can overlap other intervals.</small></details>"
            )
        if turn["findings"]:
            parts.append("<h3>Findings</h3>")
            for f in sorted(
                turn["findings"],
                key=lambda f: (
                    -(
                        (f["window"][1] - f["window"][0])
                        if f.get("window") and None not in f["window"]
                        else 0
                    )
                ),
            ):
                lines = ", ".join(map(str, f["lines"]))
                parts.append(
                    f"<details open><summary><b>{esc(f['rule'])}</b></summary>{esc(f['message'])}"
                )
                if f.get("window") and None not in f["window"]:
                    parts.append(
                        f" Observed interval: {seconds(f['window'][1] - f['window'][0])}."
                    )
                if lines:
                    parts.append(f" <small>Transcript lines {esc(lines)}</small>")
                parts.append(evidence(f.get("trace")) + "</details>")
        if turn.get("gaps"):
            biggest = turn["gaps"][0]
            parts.append(
                f"<p>Longest interval outside observed tool calls: {seconds(biggest[1] - biggest[0])}, beginning {seconds(biggest[0] - turn['start'])} into the turn.</p>"
            )
        if turn.get("operation_spans"):
            parts.append(
                "<details open><summary>Timed component operations</summary><table><tr><th>Component</th><th>Operation</th><th>Inclusive duration</th></tr>"
            )
            for span in turn["operation_spans"]:
                parts.append(
                    f"<tr><td>{esc(span['component'])}</td><td>{esc(span['operation'])}</td><td>{seconds(span['duration_ms'])}</td></tr>"
                )
            parts.append("</table></details>")
        parts.append(
            "<h3>Tool timeline</h3><table><tr><th>Start</th><th>Operation</th><th>Elapsed</th><th>Evidence</th></tr>"
        )
        for call in turn["calls"]:
            start, end = call["start"], call["end"]
            elapsed = end - start if start is not None and end is not None else None
            offset = (
                start - turn["start"]
                if start is not None and turn["start"] is not None
                else None
            )
            codes = ", ".join(call["codes"])
            parts.append(
                f"<tr><td>{seconds(offset)}</td><td>{esc(call['operation'])}<br><small>{esc(codes)}</small></td><td>{seconds(elapsed)}{breakdown(call)}</td><td>Lines {esc(call['line'])} / {esc(call['result_line'] or 'pending')}</td></tr>"
            )
        parts.append("</table>")
        if turn["events"]:
            parts.append(
                f"<details><summary>Trace events ({len(turn['events'])})</summary>{evidence(turn['events'])}</details>"
            )
        parts.append("</article>")
    if report["session_events"]:
        parts.append(
            "<details><summary>Events outside of turns</summary>"
            + evidence(report["session_events"])
            + "</details>"
        )
    return "".join(parts) + "</html>"


def render_summary(data, links):
    rows = []
    for finding in data["findings"]:
        examples = [
            f'<a href="{esc(links[e["path"]])}#turn-{e["turn"]}">{esc(e["session"])} · turn {e["turn"]}</a>'
            for e in finding["examples"]
        ]
        elapsed = (
            seconds(finding["observed_ms"]) if finding["observed_ms"] else "unmeasured"
        )
        rows.append(
            f"<tr><td>{esc(finding['rule'])}</td><td>{finding['turns']}</td><td>{elapsed}</td>"
            + "<td>"
            + "<br>".join(examples)
            + "</td></tr>"
        )
    return (
        f'<!doctype html><html lang="en"><meta charset="utf-8"><title>Flow session findings</title>'
        "<style>body{font:16px/1.5 system-ui;max-width:70rem;margin:2rem auto;padding:0 1rem}td,th{padding:.55rem;text-align:left;vertical-align:top;border-bottom:1px solid #bbb}table{border-collapse:collapse}a{color:#005977}</style>"
        f"<h1>Flow session findings</h1><p>{data['sessions']} sessions · {data['turns']} turns · "
        f"{data['turns_with_trace_events']} turns with trace events · {seconds(data['recovery_ms'])} in measured recovery intervals</p>"
        "<table><tr><th>Finding</th><th>Affected turns</th><th>Recovery interval</th><th>Examples</th></tr>"
        + "".join(rows)
        + "</table></html>"
    )
