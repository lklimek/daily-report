---
name: token-usage-report
description: "Report local Claude Code and Codex CLI token usage by provider, model, reasoning effort, repository, PR, or day. Use for token usage audits and comparisons across billing or quota windows."
allowed-tools: ["Bash", "Read"]
---

# Token Usage Report

Run the bundled script with Python 3.9+ and system timezone data. Git resolves
repository origins. Authenticated GitHub CLI adds PRs through read-only queries.

```bash
python3 .claude/skills/token-usage-report/scripts/token_usage.py \
  --since 2026-11-01 --until now --split-at 2026-11-28T01:08+01:00
```

- The default range is the current month. Dates and unzoned times use Europe/Warsaw.
  The end is exclusive. Repeat `--split-at` with offset-aware times inside the range.
- Use `--provider anthropic` or `--provider openai` for one source.
- `--group-by` accepts `provider,model,effort,repo,pr,day`. The default omits
  `day`. `--top N` limits displayed rows and preserves full interval totals.
- `--json` emits the same report as JSON. Use `--no-gh` to skip PR lookups.
- `--html PATH` also writes a standalone dashboard. Its daily charts and full
  provider, model, effort, repository and PR breakdown use the same period and
  provider selection regardless of the stdout grouping or row limit.

## Methodology

- **Claude Code** reads the main and subagent transcripts under
  `~/.claude/projects/`. Repeated assistant messages share a message ID and request
  ID. The copy with the largest output count supplies usage. Synthetic and empty
  usage entries are skipped. The earliest surviving timestamp is reported
  because transcript cleanup can remove older usage.
- **Codex CLI** reads all threads under `~/.codex/sessions/`, including
  subagents, guardian reviews, Claude Code, and `codex exec`. Changes in
  cumulative usage are attributed to the current turn context. The last
  usage is used for initial or reset counters when supplied, and for events
  without cumulative counts. Equal cumulative snapshots count once. With
  only last usage, identical timestamped events can be recognized as repeats.
  Cache reads are subtracted from input. Reasoning output is included in output.
- **Attribution** uses the session cwd's GitHub origin or Codex's recorded
  repository URL, with the cwd as fallback. PR lookups are shared by repository
  and branch. Common integration branches and the repository's default branch
  when known leave PR blank. Stacked parents are eligible for attribution.
  For a reused branch, a usage record gets a PR only if exactly one candidate
  was open at its timestamp, including across close and reopen events. Missing
  branches, no matches, and failed lookups also leave PR blank. Missing effort
  and PR percentages are weighted by total tokens.

These figures describe usage in surviving logs. PR mapping depends on the
repository and recorded branch, and old or reused branch names can limit it.
