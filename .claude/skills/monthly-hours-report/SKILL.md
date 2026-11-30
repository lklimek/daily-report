---
name: monthly-hours-report
description: Estimate monthly work and overtime from the host's Claude Code and Codex CLI activity logs. Use for a month or a day-by-day breakdown.
---

# Monthly hours report

Run the bundled script from this skill's directory:

```bash
python3 scripts/compute_hours.py \
  --year 2026 --month 11 --by-project --json --html /path/to/hours.html
```

- Default calendar is Europe/Warsaw. Pass `--utc` for UTC dates.
- Default gap is 30 minutes (`--gap-min`). Monthly overtime equals merged
  hours minus Monday–Friday workdays times 8 hours (`--standard-hours`).
  The norm includes public holidays unless separately adjusted by the user.
- `--no-codex` restricts the time estimate to Claude. Codex tool-call
  evidence can still exclude relays received by Claude. `--by-project` adds project
  totals and daily allocations. `--html` writes an offline Polish dashboard
  and implies `--by-project`. Combine it with `--json` to emit JSON on stdout.

## Human input and duplicates

- **Claude transcripts:** Read primary `~/.claude/projects/*/*.jsonl`
  transcripts. Exclude nested subagent files, sidechain and agent records,
  meta, compaction summaries, machine origins, teammate messages, task
  notifications, and generated local command output. Retain human slash
  commands where the transcript records their submission.
- **Claude fallback:** For each reporting-zone date with eligible transcript
  input, use that day's transcript events. Otherwise use eligible entries
  from `~/.claude/history.jsonl`. Report a day with neither as `none`.
  History captures input submissions including Herdr paste, so it needs
  the same relay filtering.
- **Codex:** Read rollout records under `~/.codex/sessions` by event time.
  Require `thread_source == "user"` and exclude `codex_exec` and
  `Claude Code` originators. Keep user messages with `user.text` content
  metadata. This removes injected AGENTS.md and environment context.
- **Herdr:** A pane paste can carry human metadata in either tool. Drop
  `[DISPATCH]`, `[DISPATCH from pane …]` and the dispatcher's standard
  automatic compaction prompt. For unmarked relays, match literal text
  from logged `herdr agent prompt` calls to input in a different session
  within 30 seconds. Unmarked relays with missing evidence or dynamically
  assembled text may remain.
- **Identity:** Deduplicate Claude UUIDs and Codex message IDs. Also
  collapse identical tool/time/text occurrences. Codex forks can change
  the rollout timestamp. Prefer the original `create_time` where
  available, at millisecond resolution, then use the earliest observed
  timestamp for a stable ID. In the merged stream only, collapse identical
  timestamp and trimmed text across tools. Standalone tool totals keep their own events.

## Time and projects

Sort the accepted events into one timeline. A positive consecutive gap
up to the threshold contributes its elapsed time. Longer gaps contribute
zero. There is no tail after the final event and a lone prompt gives
zero. Evaluate adjacent events around the month, clip elapsed intervals
to its boundaries, and split at local midnight. Compute elapsed time
in UTC so daylight-saving changes do not alter durations. Round hours
only for display. Claude and Codex standalone totals may overlap.

Each counted interval goes to the project of its earlier event. Resolve
the event's working directory to `remote.origin.url` as `owner/repo`,
preferring recorded Codex Git metadata where it matches the working
directory. Fall back to the working-directory
path, or `(unknown)` if absent. JSON includes seconds for the merged
total, the days, and the project allocations.

For coordination directories, divide the earlier prompt's interval by project
reference counts. Prompt references count 3×, and assistant tool inputs
count 1× through the next human prompt in the same Claude transcript file
(or through its end). History and Codex events supply prompt text only.
Without recognized references, use `koordynacja (nieprzypisane)`.
Allocation preserves elapsed time to the microsecond. JSON includes daily and
monthly `dispatcher_project_seconds` as a subset of `project_seconds`.

The default coordination directory is `/home/ubuntu/git`. Repeat
`--split-dir PATH` to supply a different list. `--project-map FILE` merges a
JSON object into the built-in aliases, for example
`{"td-ci": "dashpay/tenderdash", "w6W:p3": "dashpay/tenderdash", "TD": "dashpay/tenderdash"}`.
Uppercase alphabetic keys match numbered decision IDs. GitHub links, GitHub
CLI repo arguments, and `owner/repo#123` references also count. Plain
`owner/repo` references and paths must match the map or a repo seen in the
merged timeline.
Unmapped aliases, bare PR numbers, and reused pane IDs can leave attribution
incomplete or ambiguous.

## Caveats

- Claude transcript retention is rolling. When only input history is
  available, report the affected dates. History can miss submissions,
  including possible Remote Control input, and is an incomplete proxy
  for time.
- Codex input history is unsuitable as a fallback because it lacks
  thread provenance. Missing rollout evidence leaves activity unverified.
- Log-based time measures the interval between verified prompts. It
  cannot recover work outside the tools, time after the final prompt,
  or relay provenance absent from both the sender and receiver logs.
