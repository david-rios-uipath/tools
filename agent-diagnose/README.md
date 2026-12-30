# Agent Diagnose

A local developer tool for finding where a Flow coding-agent turn spent time, which retries recur, and what evidence identifies the writer of a changed prompt. All tool code lives in this directory.

## Read a past session

From this directory, use Python 3.11+ or the equivalent `pnpm agent:diagnose` script.

```sh
python3 diagnose.py list
python3 diagnose.py show fixtures/inline-agent.jsonl
python3 diagnose.py show <session-id-or-transcript-path> --json
python3 diagnose.py evidence <session-id> <transcript-line-number>
python3 diagnose.py summary --html
```

`show` opens a local HTML report with the slowest turn first. Each finding points to transcript lines or individual trace records. `evidence` prints the selected original tool input and result to your terminal. `summary --html` prints the path to a local index with links to affected turns. Use `summary --json` for comparisons.

The reader discovers Claude Code and Codex JSONL sessions created in bridge working folders, including deleted folders. It respects `CLAUDE_CONFIG_DIR` and `CODEX_HOME`. Pass a path directly to inspect a session from another directory. Reports and new recordings live under `$XDG_STATE_HOME/agent-diagnose`, defaulting to `~/.local/state/agent-diagnose`.

## Record a new session

Use Node.js 22+, bun, and an installed `uip` with `bridge connect --port` support on macOS or Linux. Install the local relay dependency once with `bun install --frozen-lockfile`. Copy the pairing code from Automate and launch the bridge through the tool.

```sh
python3 diagnose.py record <pairing-code> --agent claude
# Or use --agent codex.
```

After the agent exits, use `list` and `show` as above. Recording uses the existing bridge's pairing and origin checks. A temporary executable directory applies to the child process tree. CLI calls that bypass its PATH or a sandbox that discards the recording environment can leave gaps. For supported Flow commands, the recorder times the CLI process and its nested builder SDK process separately. Their durations are inclusive. Direct SDK executions that bypass the recorded CLI have no SDK span. The relay sees project reads, saves, merge conflicts and returned values. Prompt values in the trace are session-specific fingerprints. The existing provider transcript and generated report contain local conversation data.

For editor-side evidence, start the development portal from a second terminal before pairing:

```sh
node portal.mjs ~/code/flow-workbench2
```

This starts the checkout's existing Vite configuration and adds observation points in memory. A compatible checkout records prompt changes during companion-file reloads, hydration and three-way merges. A trusted prompt-input event establishes interaction with that field. Reloads and input gestures can be delivered with a later save. Closing the connection before the next save can leave these events unobserved. An unsupported editor revision prints a notice and the bridge-level recorder remains available.

## Compare CLI versions

`bench` opens a local page where you pick two `uip` versions, write a prompt and start a comparison. Each side runs the prompt several times against the real Automate page on alpha, and the report compares `uip` calls, fix calls, agent time and tokens.

One-time setup:

```sh
podman machine init agent-bench --cpus 8 --memory 16384 --disk-size 20 -v ""
claude setup-token   # save the token, alone, to ~/.config/agent-bench/claude-token (chmod 600)
(cd bench/ui && bun install --frozen-lockfile && bun run build)
```

The runs use the shared Flow e2e test account. Its password is read from `PLAYWRIGHT_PASSWORD` in `~/code/flow-workbench2/.env`; set `AGENT_BENCH_ENV_FILE` to use another file.

Start it:

```sh
python3 diagnose.py bench   # opens http://127.0.0.1:47700 with a one-time key
```

What a run does:

1. Starts a fresh container with that side's CLI, skills and Claude Code.
2. Opens a new automation in a headless browser and pairs it with `uip bridge connect`.
3. Lets Claude work unattended until it ends or hits the time limit, then saves the transcript, a video and screenshots.

Comparisons are kept in `~/.local/state/agent-diagnose/bench/`. The automations the runs create stay in the test account until you click "Delete this comparison's automations" in a report; that deletes only the automations that comparison recorded.

## Interpret a finding

- Tool time is the union of recorded call-to-result intervals within a turn. A compound shell call has one interval. Provider-reported thinking and tool-input streaming have their own timings and can overlap other measurements.
- A recovery interval spans two explicit observations. For example, a stale-baseline refusal ends at the next successful merge of that original. A second finding can track when a later merge actually writes to the original destination. Cross-session totals count overlapping windows once per turn.
- A conflict note can arrive after the save it describes. The merge result identifies the selected value. The editor probe identifies the operation that changed a field when it observes the before and after values directly. A filesystem hash changing during a CLI command establishes a time window. Concurrent writers remain possible.
- The built-in fixture preserves the example turn's timing with synthetic contents. It has 21 tool calls, 20.703 seconds of tool activity and an 82.033-second duration.

## Verify locally

```sh
python3 -m unittest discover
(cd bench/ui && bun run test)
FLOW_WORKBENCH_ROOT=~/code/flow-workbench2 node --test *.test.mjs
node smoke_bridge.mjs
```

The smoke check starts the installed CLI on a temporary loopback port. A scripted coding agent edits a disposable project, a test editor returns a conflicting prompt, and the test reads the resulting local report. It requires no tenant or model invocation.
