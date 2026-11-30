#!/usr/bin/env python3
"""Report local Claude Code and Codex CLI token usage."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from token_usage_html import write_html

WARSAW = ZoneInfo("Europe/Warsaw")
PROVIDERS = ("anthropic", "openai")
DEFAULT_GROUPS = ("provider", "model", "effort", "repo", "pr")
GROUPS = (*DEFAULT_GROUPS, "day", "agent")
ORCHESTRATOR = "(orchestrator)"
UNNAMED_SUBAGENT = "(subagent)"
CODEX_TYPES = (b'"session_meta"', b'"turn_context"', b'"token_count"')
GITHUB_REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")
BASE_BRANCH = re.compile(r"main|master|dev|develop|release/.+|v[0-9]+(?:\.[0-9]+)*-dev")


class Tokens(NamedTuple):
    input: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0
    reasoning_output: int = 0

    @property
    def total(self):
        return self.input + self.cache_write + self.cache_read + self.output

    def __add__(self, other):
        return Tokens(*(left + right for left, right in zip(self, other)))

    def __sub__(self, other):
        return Tokens(*(left - right for left, right in zip(self, other)))

    def as_dict(self):
        return dict(self._asdict(), total=self.total)


@dataclass(frozen=True)
class Entry:
    timestamp: datetime
    provider: str
    tokens: Tokens
    model: str | None = None
    effort: str | None = None
    cwd: str | None = None
    branch: str | None = None
    origin: str | None = None
    recorded_url: str | None = None
    agent_type: str | None = None
    session: str | None = None

    @property
    def agent(self):
        if self.provider == "openai":
            return self.origin or "other"
        return self.agent_type or ORCHESTRATOR


def parse_time(value, require_zone=False):
    if not isinstance(value, str):
        raise ValueError("expected an ISO date or datetime")
    time = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if time.tzinfo is None:
        if require_zone:
            raise ValueError("split timestamps require an explicit UTC offset")
        time = time.replace(tzinfo=WARSAW)
    try:
        return time.astimezone(WARSAW).astimezone(timezone.utc)
    except OverflowError as error:
        raise ValueError(
            "timestamp outside supported range in UTC or Europe/Warsaw"
        ) from error


def log_time(record):
    try:
        return parse_time(record.get("timestamp"))
    except ValueError:
        return None


def warsaw_time(timestamp):
    return timestamp.astimezone(WARSAW).isoformat() if timestamp else None


def records(path, markers=()):
    if path.is_symlink():
        return
    try:
        with path.open("rb") as handle:
            for line in handle:
                if markers and not any(marker in line for marker in markers):
                    continue
                try:
                    record = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(record, dict):
                    yield record
    except OSError as error:
        print(f"Skipped a session log ({error.strerror}).", file=sys.stderr)


def mapping(value):
    return value if isinstance(value, dict) else {}


def label(value):
    return value if isinstance(value, str) and value else None


def token_fields(usage, input_key, write_key, read_key):
    values = (
        usage.get(key)
        for key in (
            input_key,
            write_key,
            read_key,
            "output_tokens",
            "reasoning_output_tokens",
        )
    )
    return Tokens(
        *(value if type(value) is int and value >= 0 else 0 for value in values)
    )


def matches_project(project, terms):
    return not terms or any(term in (project or "").casefold() for term in terms)


def claude_subagent_type(path):
    sidecar = path.with_suffix(".meta.json")
    if path.name.startswith("agent-") and not sidecar.is_symlink():
        try:
            meta = mapping(json.loads(sidecar.read_text(encoding="utf-8")))
            return label(meta.get("agentType")) or UNNAMED_SUBAGENT
        except (OSError, ValueError, RecursionError):
            pass
    return UNNAMED_SUBAGENT


def claude_usage(root, project_terms=()):
    earliest = None
    messages = {}
    without_id = []
    paths = sorted((*root.glob("*/*.jsonl"), *root.glob("*/*/subagents/*.jsonl")))
    for path in paths:
        parts = path.relative_to(root).parts
        if path.is_symlink() or not matches_project(parts[0], project_terms):
            continue
        agent_type = ORCHESTRATOR if len(parts) == 2 else claude_subagent_type(path)
        session = str(path)
        for record in records(path):
            timestamp = log_time(record)
            if timestamp is None:
                continue
            if earliest is None or timestamp < earliest:
                earliest = timestamp
            if record.get("type") != "assistant":
                continue
            message = mapping(record.get("message"))
            model = label(message.get("model"))
            if model == "<synthetic>":
                continue
            tokens = token_fields(
                mapping(message.get("usage")),
                "input_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
            )
            if not tokens.total:
                continue
            entry = Entry(
                timestamp=timestamp,
                provider="anthropic",
                tokens=tokens,
                model=model,
                effort=label(record.get("perTurnEffort"))
                or label(record.get("effort")),
                cwd=label(record.get("cwd")),
                branch=label(record.get("gitBranch")),
                agent_type=agent_type,
                session=session,
            )
            message_id = label(message.get("id"))
            if message_id is None:
                without_id.append(entry)
                continue
            key = (message_id, label(record.get("requestId")))
            previous = messages.get(key)
            # Streamed copies share input counts. The largest output is the final usage.
            if previous is None or (tokens.output, timestamp) >= (
                previous.tokens.output,
                previous.timestamp,
            ):
                messages[key] = entry
    return [*messages.values(), *without_id], earliest


def codex_origin(session):
    thread_source = session.get("thread_source")
    source = session.get("source")
    if thread_source == "guardian_review" or mapping(source).get("subagent") == {
        "other": "guardian"
    }:
        return "guardian_review"
    if thread_source == "subagent" or "subagent" in mapping(source):
        return "subagent"
    originator = session.get("originator")
    if originator == "codex_exec" or source == "exec":
        return "codex_exec"
    if originator == "Claude Code":
        return "claude_code"
    if originator in ("codex-tui", "codex_cli_rs") or source in ("cli", "tui"):
        return "human_tui"
    if originator == "codex_vscode" or source == "vscode":
        return "human_ide"
    return "other"


def codex_tokens(info, key):
    usage = mapping(info.get(key))
    if not usage:
        return None
    return token_fields(
        usage, "input_tokens", "cache_write_input_tokens", "cached_input_tokens"
    )


class CodexCounter:
    def __init__(self):
        self.cumulative = None
        self.pending = Tokens()
        self.observed_last = set()

    def delta(self, info, timestamp):
        cumulative = codex_tokens(info, "total_token_usage")
        last = codex_tokens(info, "last_token_usage")
        key = timestamp, last
        repeated_last = key in self.observed_last
        if last is not None:
            self.observed_last.add(key)
        if cumulative is None:
            # Without a cumulative counter, only identical timestamped events can be recognized.
            if last is None or repeated_last:
                return Tokens()
            self.pending += last
            return last
        if cumulative == self.cumulative:
            return Tokens()
        advance = cumulative - (self.cumulative or Tokens())
        reset = min(advance) < 0
        if last is not None and (self.cumulative is None or reset):
            # A resumed rollout can start with usage inherited from an earlier file.
            already_counted = repeated_last or (
                self.pending.total and cumulative == self.pending
            )
            delta = Tokens() if already_counted else last
        else:
            if reset:
                advance = cumulative
            # An earlier event may have supplied part of this advance through last alone.
            delta = Tokens(*(max(value, 0) for value in advance - self.pending))
        self.cumulative = cumulative
        self.pending = Tokens()
        return delta


def codex_usage(path, project_terms=()):
    session = {}
    context = {}
    counter = CodexCounter()
    rollout = str(path)
    for record in records(path, CODEX_TYPES):
        kind = record.get("type")
        payload = mapping(record.get("payload"))
        if kind == "session_meta":
            session = payload
        elif kind == "turn_context":
            context = payload
        elif kind == "event_msg" and payload.get("type") == "token_count":
            timestamp = log_time(record)
            if timestamp is None:
                continue
            raw = counter.delta(mapping(payload.get("info")), timestamp)
            if not raw.total:
                continue
            tokens = raw._replace(input=max(0, raw.input - raw.cache_read))
            git = mapping(session.get("git"))
            cwd = label(session.get("cwd")) or label(context.get("cwd"))
            recorded_url = label(git.get("repository_url"))
            if not (
                matches_project(cwd, project_terms)
                or matches_project(recorded_url, project_terms)
            ):
                continue
            yield Entry(
                timestamp=timestamp,
                provider="openai",
                tokens=tokens,
                model=label(context.get("model")),
                effort=label(context.get("effort")),
                cwd=cwd,
                branch=label(git.get("branch")),
                origin=codex_origin(session),
                recorded_url=recorded_url,
                session=label(session.get("id")) or rollout,
            )


def run_command(args):
    try:
        result = subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=15,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def github_repo(origin):
    if not origin:
        return None
    if origin.startswith("git@github.com:"):
        path = origin.removeprefix("git@github.com:")
    else:
        try:
            url = urlsplit(origin)
            if url.scheme not in (
                "http",
                "https",
                "ssh",
                "git",
            ) or url.hostname not in ("github.com", "ssh.github.com"):
                return None
        except ValueError:
            return None
        path = url.path.strip("/")
    repo = path.removesuffix(".git")
    return repo if GITHUB_REPO.fullmatch(repo) else None


def git_origin(cwd):
    if not cwd or not Path(cwd).is_absolute():
        return None
    return github_repo(run_command(["git", "-C", cwd, "remote", "get-url", "origin"]))


def gh_json(*args):
    output = run_command(["gh", *args])
    try:
        return json.loads(output) if output is not None else None
    except ValueError:
        return None


def default_branch(repo):
    info = gh_json("repo", "view", repo, "--json", "defaultBranchRef")
    return label(mapping(mapping(info).get("defaultBranchRef")).get("name"))


def prs_with_head(repo, branch):
    limit = 100
    while True:
        results = gh_json(
            "pr",
            "list",
            "--repo",
            repo,
            f"--head={branch}",
            "--state",
            "all",
            "--limit",
            str(limit),
            "--json",
            "number,title,state,createdAt,closedAt",
        )
        if not isinstance(results, list) or len(results) < limit:
            return results
        limit *= 2


def pr_open_intervals(repo, pr):
    opened = parse_time(pr.get("createdAt"), require_zone=True)
    closed = (
        None
        if pr.get("state") == "OPEN"
        else parse_time(pr.get("closedAt"), require_zone=True)
    )
    events = run_command(
        [
            "gh",
            "api",
            "--paginate",
            f"repos/{repo}/issues/{pr['number']}/events?per_page=100",
            "--jq",
            '.[] | select(.event == "closed" or .event == "reopened") | [.event, .created_at] | @tsv',
        ]
    )
    if events is None:
        raise ValueError("could not retrieve PR open and close events")
    transitions = []
    for line in events.splitlines():
        event, _, stamp = line.partition("\t")
        transitions.append((parse_time(stamp, require_zone=True), event))
    intervals = []
    for timestamp, event in sorted(transitions, key=lambda transition: transition[0]):
        if event == "reopened":
            opened = timestamp
        elif opened is not None:
            intervals.append((opened, timestamp))
            opened = None
    if opened is not None:
        intervals.append((opened, closed))
    return intervals


def find_prs(key):
    repo, branch = key
    results = prs_with_head(repo, branch)
    if not isinstance(results, list):
        return None, "failed"
    if not results:
        return None, "no_match"
    candidates = []
    for result in results:
        pr = mapping(result)
        number, title = pr.get("number"), pr.get("title")
        if type(number) is not int or not isinstance(title, str):
            return None, "failed"
        try:
            intervals = (
                [(None, None)] if len(results) == 1 else pr_open_intervals(repo, pr)
            )
        except ValueError:
            return None, "failed"
        candidates.append(({"number": number, "title": title}, intervals))
    return candidates, "matched"


def pr_at(lookup, timestamp):
    candidates, status = lookup
    if candidates is None:
        return None, status
    matches = [
        pr
        for pr, intervals in candidates
        if any(
            (opened is None or opened <= timestamp)
            and (closed is None or timestamp < closed)
            for opened, closed in intervals
        )
    ]
    if len(matches) == 1:
        return matches[0], "matched"
    return None, "ambiguous" if matches else "no_match"


def aggregate(entries, bounds, groups, providers, top, lookup_prs):
    attributed = attribute_entries(entries, bounds, lookup_prs)
    return summarize(attributed, bounds, groups, providers, top)


def attribute_entries(entries, bounds, lookup_prs):
    repo_at = lru_cache(maxsize=None)(git_origin)
    from_url = lru_cache(maxsize=None)(github_repo)
    selected = []
    pr_keys = set()
    for entry in entries:
        if not bounds[0] <= entry.timestamp < bounds[-1]:
            continue
        interval = bisect_right(bounds, entry.timestamp) - 1
        repo = repo_at(entry.cwd) or from_url(entry.recorded_url)
        key = (repo, entry.branch) if lookup_prs and repo and entry.branch else None
        if key and not BASE_BRANCH.fullmatch(entry.branch):
            pr_keys.add(key)
        selected.append((interval, entry, repo or entry.cwd, key))
    with ThreadPoolExecutor(max_workers=8) as pool:
        repos = sorted({repo for repo, _ in pr_keys})
        defaults = dict(zip(repos, pool.map(default_branch, repos)))
        keys = sorted(key for key in pr_keys if key[1] != defaults[key[0]])
        prs = dict(zip(keys, pool.map(find_prs, keys)))

    for index, entry, repo, key in selected:
        lookup = prs.get(key, (None, "unavailable" if lookup_prs else "skipped"))
        pr, status = pr_at(lookup, entry.timestamp)
        yield index, entry, repo, pr, status


def summarize(attributed, bounds, groups, providers, top):
    intervals = [
        Interval(start, end, providers) for start, end in zip(bounds, bounds[1:])
    ]
    for index, entry, repo, pr, status in attributed:
        intervals[index].add(entry, repo, pr, status, groups)
    return [interval.result(groups, top) for interval in intervals]


class Interval:
    def __init__(self, start, end, providers):
        self.start = start
        self.end = end
        self.providers = {provider: Tokens() for provider in providers}
        self.origins = defaultdict(Tokens)
        self.rows = defaultdict(Tokens)
        self.sessions = defaultdict(set)
        self.usage_events = Counter()
        self.coverage = defaultdict(Counter)
        self.titles = {}

    def add(self, entry, repo, pr, pr_status, groups):
        tokens = entry.tokens
        self.providers[entry.provider] += tokens
        coverage = self.coverage[entry.provider]
        if entry.effort is None:
            coverage["effort_missing_tokens"] += tokens.total
        if pr is None:
            coverage["pr_missing_tokens"] += tokens.total
        if pr_status == "failed":
            coverage["pr_lookup_failed_tokens"] += tokens.total
        if pr_status == "ambiguous":
            coverage["pr_ambiguous_tokens"] += tokens.total
        if entry.provider == "openai":
            self.origins[entry.origin or "other"] += tokens
        # Keep PR identity repo-scoped even if the repo column is hidden.
        pr_key = (repo, pr["number"]) if pr else None
        if pr_key:
            self.titles[pr_key] = pr["title"]
        dimensions = dict(
            provider=entry.provider,
            model=entry.model,
            effort=entry.effort,
            repo=repo,
            pr=pr_key,
            day=entry.timestamp.astimezone(WARSAW).date().isoformat(),
            agent=entry.agent,
        )
        row_key = tuple(dimensions[group] for group in groups)
        self.rows[row_key] += tokens
        if "agent" in groups:
            self.sessions[row_key].add((entry.provider, entry.session))
            self.usage_events[row_key] += 1

    def result(self, groups, top):
        rows = []
        ordered = sorted(self.rows, key=lambda key: (-self.rows[key].total, str(key)))
        for key in ordered[:top]:
            row = dict(zip(groups, key))
            if row.get("pr") is not None:
                repo, number = row["pr"]
                row["pr"] = {
                    "repo": repo,
                    "number": number,
                    "title": self.titles[repo, number],
                }
            if "agent" in groups:
                row.update(
                    sessions=len(self.sessions[key]),
                    usage_events=self.usage_events[key],
                )
            rows.append(dict(row, **self.rows[key].as_dict()))

        coverage = {}
        for provider, tokens in self.providers.items():
            counts = self.coverage[provider]
            coverage[provider] = {
                **{
                    field: counts[field]
                    for field in (
                        "effort_missing_tokens",
                        "pr_missing_tokens",
                        "pr_lookup_failed_tokens",
                        "pr_ambiguous_tokens",
                    )
                },
                **{
                    f"{field}_missing_pct": (
                        round(100 * counts[f"{field}_missing_tokens"] / tokens.total, 2)
                        if tokens.total
                        else None
                    )
                    for field in ("effort", "pr")
                },
            }
        return {
            "since": warsaw_time(self.start),
            "until": warsaw_time(self.end),
            "rows": rows,
            "row_count": len(ordered),
            "provider_totals": {
                key: value.as_dict() for key, value in self.providers.items()
            },
            "codex_origin_totals": {
                key: value.as_dict()
                for key, value in sorted(
                    self.origins.items(), key=lambda item: (-item[1].total, item[0])
                )
            },
            "coverage": coverage,
        }


TOKEN_COLUMNS = (
    ("input", "Uncached input"),
    ("cache_write", "Cache write"),
    ("cache_read", "Cache read"),
    ("output", "Output"),
    ("reasoning_output", "Reasoning output"),
    ("total", "Total"),
)


def text_cell(value):
    if isinstance(value, dict):
        value = f"{value['repo']}#{value['number']} {value['title']}"
    if value is None:
        return "-"
    return " ".join(
        "".join(char if char.isprintable() else " " for char in value).split()
    )


def render_text(result):
    groups = result["group_by"]
    columns = TOKEN_COLUMNS
    if "agent" in groups:
        columns += (("sessions", "Sessions"), ("usage_events", "Usage events"))
    lines = ["Token usage (Europe/Warsaw, end exclusive)"]
    if "claude_earliest_timestamp" in result:
        earliest = result["claude_earliest_timestamp"] or "none found"
        lines.append(f"Earliest surviving Claude transcript timestamp: {earliest}")
    lines.append(
        "Reasoning output is included in output. Coverage is weighted by total tokens."
    )
    if not result["pr_lookup"]:
        lines.append("PR lookup disabled.")
    for interval in result["intervals"]:
        lines.extend(("", f"{interval['since']} to {interval['until']}"))
        header = ["Summary", *(group.upper() for group in groups)]
        table = []
        for row in interval["rows"]:
            table.append((["", *(text_cell(row[group]) for group in groups)], row))
        for provider, totals in interval["provider_totals"].items():
            table.append(([f"Total {provider}", *([""] * len(groups))], totals))
        for origin, totals in interval["codex_origin_totals"].items():
            table.append(([f"OpenAI {origin}", *([""] * len(groups))], totals))
        widths = [
            max(len(name), *(len(cells[index]) for cells, _ in table))
            for index, name in enumerate(header)
        ]
        numeric_widths = [
            max(
                [
                    len(name),
                    *(len(f"{totals[key]:,}") for _, totals in table if key in totals),
                ]
            )
            for key, name in columns
        ]

        def format_row(cells, numbers):
            return "  ".join(
                [f"{cell:<{width}}" for cell, width in zip(cells, widths)]
                + [
                    f"{number:>{width}}"
                    for number, width in zip(numbers, numeric_widths)
                ]
            )

        lines.append(format_row(header, [name for _, name in columns]))
        lines.extend(
            format_row(
                cells,
                [f"{totals[key]:,}" if key in totals else "" for key, _ in columns],
            )
            for cells, totals in table
        )
        if len(interval["rows"]) < interval["row_count"]:
            lines.append(
                f"Showing {len(interval['rows'])} of {interval['row_count']} rows."
            )
        for provider, coverage in interval["coverage"].items():
            effort, pr = (
                "-" if value is None else f"{value:.2f}%"
                for value in (
                    coverage["effort_missing_pct"],
                    coverage["pr_missing_pct"],
                )
            )
            lines.append(f"{provider} missing coverage: effort {effort}, PR {pr}")
    return "\n".join(lines) + "\n"


def compact_count(count):
    if count >= 1_000_000_000:
        return f"{count / 1_000_000_000:.1f}B"
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1_000:
        return f"{count / 1_000:.0f}K"
    return str(count)


def presentation_lines(entries):
    sessions = {(entry.provider, entry.session) for entry in entries}
    agents = {(entry.provider, entry.agent) for entry in entries}
    ranked = Counter()
    named_sessions = defaultdict(set)
    for entry in entries:
        if entry.provider == "anthropic" and entry.agent not in (
            ORCHESTRATOR,
            UNNAMED_SUBAGENT,
        ):
            ranked[entry.agent] += entry.tokens.input + entry.tokens.output
            named_sessions[entry.agent].add(entry.session)

    total = sum(entry.tokens.total for entry in entries)
    lines = [
        f"{len(sessions)} sessions · {compact_count(len(entries))} usage events · "
        f"{compact_count(total)} tokens · {len(agents)} agent types"
    ]
    top = []
    for agent in sorted(ranked, key=lambda agent: (-ranked[agent], agent))[:3]:
        name = text_cell(agent.split(":")[-1])
        count = len(named_sessions[agent])
        top.append(f"{name} ({count} {'session' if count == 1 else 'sessions'})")
    if top:
        lines.append("Top: " + ", ".join(top))
    return lines


def render_presentation(entries, bounds):
    buckets = [[] for _ in bounds[1:]]
    for entry in entries:
        if bounds[0] <= entry.timestamp < bounds[-1]:
            buckets[bisect_right(bounds, entry.timestamp) - 1].append(entry)
    intervals = []
    for index, bucket in enumerate(buckets):
        lines = presentation_lines(bucket)
        if len(buckets) > 1:
            lines.insert(
                0, f"{warsaw_time(bounds[index])} to {warsaw_time(bounds[index + 1])}"
            )
        intervals.append("\n".join(lines))
    return "\n\n".join(intervals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--since", help="inclusive ISO date or datetime (default: month start)"
    )
    parser.add_argument(
        "--until", help="exclusive ISO date, datetime, or now (default: next month)"
    )
    parser.add_argument(
        "--split-at",
        action="append",
        default=[],
        metavar="TIMESTAMP",
        help="split at an ISO datetime with a UTC offset (repeatable)",
    )
    parser.add_argument(
        "--provider", choices=PROVIDERS, help="report a single provider"
    )
    parser.add_argument(
        "--projects",
        help="filter project paths or recorded repo URLs (terms separated by |)",
    )
    parser.add_argument(
        "--group-by",
        default=",".join(DEFAULT_GROUPS),
        metavar="FIELDS",
        help=f"comma-separated fields from {','.join(GROUPS)}",
    )
    parser.add_argument(
        "--top", type=int, metavar="N", help="limit grouped rows per interval"
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument(
        "--format", choices=("text", "json", "presentation"), default="text"
    )
    output.add_argument(
        "--json",
        dest="format",
        action="store_const",
        const="json",
        help="shorthand for --format json",
    )
    parser.add_argument(
        "--html", type=Path, metavar="PATH", help="also write an HTML report"
    )
    parser.add_argument("--no-gh", action="store_true", help="skip PR lookups")
    args = parser.parse_args()

    now = datetime.now(WARSAW)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    next_month = month_start.replace(
        year=now.year + (now.month == 12), month=now.month % 12 + 1
    )
    try:
        since = (
            parse_time(args.since)
            if args.since
            else month_start.astimezone(timezone.utc)
        )
        until = (
            now.astimezone(timezone.utc)
            if args.until == "now"
            else parse_time(args.until)
            if args.until
            else next_month.astimezone(timezone.utc)
        )
        splits = {parse_time(split, require_zone=True) for split in args.split_at}
    except ValueError as error:
        parser.error(str(error))
    if since >= until or any(not since < split < until for split in splits):
        parser.error("require since < until and all splits strictly inside the range")
    groups = tuple(part.strip() for part in args.group_by.split(","))
    if len(set(groups)) != len(groups) or any(group not in GROUPS for group in groups):
        parser.error("group-by requires distinct supported fields")
    if args.top is not None and args.top < 1:
        parser.error("top must be positive")

    providers = (args.provider,) if args.provider else PROVIDERS
    project_terms = tuple(
        term.strip().casefold()
        for term in (args.projects or "").split("|")
        if term.strip()
    )
    home = Path.home()
    result = {"timezone": WARSAW.key, "group_by": groups, "pr_lookup": not args.no_gh}
    entries = []
    if "anthropic" in providers:
        entries, earliest = claude_usage(home / ".claude/projects", project_terms)
        result["claude_earliest_timestamp"] = warsaw_time(earliest)
    if "openai" in providers:
        for path in sorted((home / ".codex/sessions").glob("*/*/*/*.jsonl")):
            entries.extend(codex_usage(path, project_terms))
    bounds = [since, *sorted(splits), until]
    if args.html:
        attributed = list(attribute_entries(entries, bounds, not args.no_gh))
        result["intervals"] = summarize(attributed, bounds, groups, providers, args.top)
        full_intervals = result["intervals"]
        if groups != DEFAULT_GROUPS or args.top is not None:
            full_intervals = summarize(
                attributed, bounds, DEFAULT_GROUPS, providers, None
            )
        daily = defaultdict(Tokens)
        for _, entry, *_ in attributed:
            daily[entry.timestamp.astimezone(WARSAW).date(), entry.provider] += (
                entry.tokens
            )
        try:
            write_html(
                args.html,
                full_intervals,
                daily,
                [bound.astimezone(WARSAW) for bound in bounds],
                datetime.now(WARSAW),
                TOKEN_COLUMNS,
            )
        except OSError as error:
            parser.exit(1, f"{parser.prog}: could not write HTML: {error}\n")
    elif args.format != "presentation":
        result["intervals"] = aggregate(
            entries, bounds, groups, providers, args.top, not args.no_gh
        )
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.format == "presentation":
        print(render_presentation(entries, bounds))
    else:
        print(render_text(result), end="")


if __name__ == "__main__":
    main()
