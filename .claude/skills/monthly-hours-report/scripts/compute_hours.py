#!/usr/bin/env python3
"""Estimate monthly worked hours from human Claude Code and Codex turns."""

import argparse
import json
import math
import re
import shlex
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

PROJECTS_ROOT = Path.home() / ".claude/projects"
HISTORY_PATH = Path.home() / ".claude/history.jsonl"
CODEX_SESSIONS_ROOT = Path.home() / ".codex/sessions"
WARSAW = ZoneInfo("Europe/Warsaw")
UTC = timezone.utc
MICROSECONDS = timedelta(microseconds=1)
HOUR = 3_600_000_000
DEFAULT_SPLIT_DIRS = (Path("/home/ubuntu/git"),)
UNASSIGNED_COORDINATION = "koordynacja (nieprzypisane)"
DEFAULT_PROJECT_MAP = {
    "det": "dashpay/dash-evo-tool",
    "det2": "dashpay/dash-evo-tool",
    "DE": "dashpay/dash-evo-tool",
    "DET": "dashpay/dash-evo-tool",
    "w71": "dashpay/dash-evo-tool",
    "td": "dashpay/tenderdash",
    "td-ci": "dashpay/tenderdash",
    "TD": "dashpay/tenderdash",
    "w6W": "dashpay/tenderdash",
    "plat": "dashpay/platform",
    "PL": "dashpay/platform",
    "PLAT": "dashpay/platform",
    "w6T": "dashpay/platform",
    "cl": "lklimek/claudius",
    "claudius": "lklimek/claudius",
    "CL": "lklimek/claudius",
    "w72": "lklimek/claudius",
    "diffpilot": "lklimek/diffpilot",
    "w78": "lklimek/diffpilot",
    "gamiscreen": "lklimek/gamiscreen",
    "w77": "lklimek/gamiscreen",
    "dash-evo-tool": "dashpay/dash-evo-tool",
    "tenderdash": "dashpay/tenderdash",
}
REPO_OWNER = r"[a-zA-Z0-9][a-zA-Z0-9_-]*"
REPO_BASENAME = r"[a-zA-Z0-9_.-]+"
REPOSITORY = rf"{REPO_OWNER}/{REPO_BASENAME}"
GH_SHORT_REPO = re.compile(r"(\bgh\s+[^;\r\n&|]*?(?<![\w-]))-R(?=\s|=)")
DISPATCH = re.compile(r"^\[DISPATCH(?:\s+from\s+pane[^\]]*)?\]", re.I)
HERDR = re.compile(
    r"\bherdr(?:\s+--[^\s]+(?:\s+[^\s]+)?)*?\s+agent\s+prompt\s+[^\s;]+\s+"
)
COMMAND = re.compile(r"<command-name>(.*?)</command-name>", re.S)
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
INJECTED = re.compile(
    r"^<(?:local-command-(?:stdout|stderr|caveat)|task-notification|"
    r"teammate-message|system-reminder)(?:\s|>)"
)
TEAMMATE = re.compile(r"<teammate-message(?:\s|>)")
MACHINE_ORIGINATORS = {"codex_exec", "Claude Code"}
DOW = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass(frozen=True)
class Event:
    at: datetime
    text: str
    tool: str
    cwd: str = ""
    session: str = ""
    identifier: str = ""
    origin_url: str = ""
    recorded_at: datetime | None = None
    transcript: Path | None = None


def parse_ts(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo is not None else None


def local_midnight(day, zone):
    return datetime.combine(day, datetime.min.time(), zone).astimezone(UTC)


def month_start_days(year, month):
    return date(year, month, 1), date(year + (month == 12), month % 12 + 1, 1)


def records(path, includes):
    try:
        with path.open("rb") as stream:
            for line in stream:
                if includes(line):
                    try:
                        record = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if isinstance(record, dict):
                        yield record
    except FileNotFoundError:
        # Claude can expire a transcript after enumeration.
        return


def content_text(content, kind):
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    return "\n".join(
        block["text"]
        for block in content
        if isinstance(block, dict)
        and block.get("type") == kind
        and isinstance(block.get("text"), str)
        and block["text"].strip()
    ).strip()


def submitted_command(text):
    name = COMMAND.search(text) if text.startswith("<command-name>") else None
    if name is None:
        return text
    args = COMMAND_ARGS.search(text)
    return f"{name[1]} {args[1] if args else ''}".strip()


def is_dispatch(text):
    return bool(
        DISPATCH.match(text) or text.startswith("/compact Keep: current assignment")
    )


def claude_text(record):
    if (
        record.get("isMeta")
        or record.get("isCompactSummary")
        or record.get("isSidechain")
        or "agentName" in record
        or (record.get("origin") or {}).get("kind")
        in {"task-notification", "peer", "coordinator"}
    ):
        return ""
    text = content_text((record.get("message") or {}).get("content"), "text")
    if (
        INJECTED.match(text)
        or TEAMMATE.search(text)
        or text.startswith("Another Claude session sent a message")
    ):
        return ""
    return submitted_command(text)


def herdr_prompts(command):
    if not isinstance(command, str):
        return
    for match in HERDR.finditer(command):
        lexer = shlex.shlex(command[match.end() :], posix=True)
        lexer.whitespace_split = True
        try:
            text = lexer.get_token()
        except ValueError:
            continue
        if text and not text.startswith(("-", "$")):
            yield text.strip()


def claude_event(record, path, at):
    text = claude_text(record)
    if text and not is_dispatch(text):
        return Event(
            at,
            text,
            "claude",
            record.get("cwd") or "",
            record.get("sessionId") or path.stem,
            record.get("uuid") or "",
            transcript=path,
        )
    return None


def scan_transcripts(paths, end, relay_start, relays):
    events = []
    for path in paths:
        for record in records(
            path,
            lambda line: b'"user"' in line or b"herdr" in line,
        ):
            at = parse_ts(record.get("timestamp"))
            if at is None or at >= end:
                continue
            session = record.get("sessionId") or path.stem
            if record.get("type") == "user":
                event = claude_event(record, path, at)
                if event is not None:
                    events.append(event)
            elif record.get("type") == "assistant" and at >= relay_start:
                for block in (record.get("message") or {}).get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        command = (block.get("input") or {}).get("command")
                        for text in herdr_prompts(command):
                            relays[text].append((at, session))
    return events


def scan_history(path, start, end):
    for record in records(path, lambda _: True):
        timestamp = record.get("timestamp")
        if not isinstance(timestamp, (int, float)):
            continue
        try:
            at = datetime.fromtimestamp(timestamp / 1000, UTC)
        except (ValueError, OverflowError, OSError):
            continue
        text = record.get("display")
        if start <= at < end and isinstance(text, str) and text.strip():
            text = text.strip()
            if not is_dispatch(text):
                yield Event(
                    at,
                    text,
                    "claude",
                    record.get("project") or "",
                    record.get("sessionId") or "",
                )


def codex_creation_time(fields, recorded_at):
    value = fields.get("create_time")
    if isinstance(value, (int, float)) and math.isfinite(value):
        try:
            at = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(
                milliseconds=int(value * 1000)
            )
        except OverflowError:
            return recorded_at
        if at <= recorded_at:
            return at
    return recorded_at


def scan_codex(paths, end, relay_start, relay_end, relays, include_events):
    calls = {}
    for path in paths:
        metadata = {}
        interactive = False
        contexts = {}
        for record in records(
            path,
            lambda line: (
                b'"session_meta"' in line
                or (b'"response_item"' in line and b"herdr" in line)
                or (
                    include_events
                    and (
                        b'"turn_context"' in line
                        or (b'"response_item"' in line and b'"user"' in line)
                    )
                )
            ),
        ):
            kind = record.get("type")
            payload = record.get("payload") or {}
            if kind == "session_meta":
                metadata = payload
                interactive = (
                    include_events
                    and payload.get("thread_source") == "user"
                    and payload.get("originator") not in MACHINE_ORIGINATORS
                )
                continue
            if (
                kind == "response_item"
                and payload.get("type") == "function_call"
                and payload.get("name") == "exec_command"
                and "herdr" in str(payload.get("arguments", ""))
            ):
                at = parse_ts(record.get("timestamp"))
                call_id = payload.get("call_id")
                if at and at < relay_end:
                    try:
                        args = json.loads(payload["arguments"])
                    except (ValueError, TypeError):
                        continue
                    session = metadata.get("id") or path.stem
                    for text in herdr_prompts(
                        args.get("cmd") if isinstance(args, dict) else None
                    ):
                        key = (call_id or (session, at), text)
                        candidate = (at, session)
                        calls[key] = min(candidate, calls.get(key, candidate))
                continue
            if not interactive:
                continue
            if kind == "turn_context":
                if payload.get("turn_id") and payload.get("cwd"):
                    contexts[payload["turn_id"]] = payload["cwd"]
                continue
            if (
                kind != "response_item"
                or payload.get("type") != "message"
                or payload.get("role") != "user"
            ):
                continue
            stamped = parse_ts(record.get("timestamp"))
            fields = payload.get("internal_chat_message_metadata_passthrough") or {}
            kinds = fields.get("content_item_kinds") or []
            if stamped is None or "user.text" not in kinds:
                continue
            at = codex_creation_time(fields, stamped)
            if at >= end:
                continue
            content = payload.get("content")
            if isinstance(content, list) and len(content) == len(kinds):
                content = [
                    block
                    for block, field in zip(content, kinds)
                    if field == "user.text"
                ]
            text = content_text(content, "input_text")
            if text and not is_dispatch(text):
                cwd = contexts.get(fields.get("turn_id")) or metadata.get("cwd") or ""
                yield Event(
                    at,
                    text,
                    "codex",
                    cwd,
                    metadata.get("id") or path.stem,
                    payload.get("id") or "",
                    (metadata.get("git") or {}).get("repository_url") or ""
                    if cwd == metadata.get("cwd")
                    else "",
                    stamped,
                )

    for (_, text), (at, session) in calls.items():
        if at >= relay_start:
            relays[text].append((at, session))


def event_order(event):
    return (
        event.at,
        event.tool,
        event.recorded_at or event.at,
        event.session,
        event.identifier,
        event.text,
    )


def deduplicate(events):
    seen_ids = set()
    seen_copies = set()
    for event in sorted(events, key=event_order):
        identifier = event.tool, event.identifier
        copy_key = event.tool, event.at, event.text
        if event.identifier and identifier in seen_ids:
            continue
        if event.identifier:
            seen_ids.add(identifier)
        if copy_key not in seen_copies:
            seen_copies.add(copy_key)
            yield event


def is_relay(event, relays):
    return any(
        session != event.session
        and timedelta(0) <= event.at - at <= timedelta(seconds=30)
        for at, session in relays.get(event.text, ())
    )


def merge_tools(claude, codex):
    seen = set()
    for event in sorted([*claude, *codex], key=event_order):
        key = event.at, event.text
        if key not in seen:
            seen.add(key)
            yield event


def repo_name(url):
    if "://" in url:
        try:
            remote = urlsplit(url)
        except ValueError:
            return ""
        path = remote.path if remote.hostname else ""
    else:
        match = re.fullmatch(r"(?:[^/@:]+@)?[^/:]+:(.+)", url)
        path = match[1] if match else ""
    parts = path.strip("/").removesuffix(".git").split("/")
    return "/".join(parts[-2:]) if len(parts) >= 2 else ""


@cache
def current_origin(cwd):
    if not cwd or not Path(cwd).is_absolute():
        return ""
    try:
        result = subprocess.run(
            ["git", "-C", cwd, "config", "--local", "--get", "remote.origin.url"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def project_of(event):
    return (
        repo_name(event.origin_url)
        or repo_name(current_origin(event.cwd))
        or event.cwd
        or "(unknown)"
    )


def project_matcher(project_map, direct_repos):
    def alternatives(names):
        return "|".join(
            re.escape(name)
            for name in sorted(names, key=lambda name: (-len(name), name))
        )

    prefixes = {
        key.lower(): repo
        for key, repo in project_map.items()
        if key.isalpha() and key.isupper()
    }
    aliases = {
        key.lower(): repo
        for key, repo in project_map.items()
        if not (key.isalpha() and key.isupper())
    }
    repositories = {
        repo.lower(): repo for repo in [*sorted(direct_repos), *project_map.values()]
    }
    basenames = defaultdict(set)
    for repo in repositories.values():
        basenames[repo.split("/")[1].lower()].add(repo)
    paths = {
        name: next(iter(repos)) for name, repos in basenames.items() if len(repos) == 1
    }
    paths.update(aliases)
    pattern = re.compile(
        r"""(?:(?<![\w.-])github\.com[/:]|"""
        r"""(?:(?<![\w-])--repo(?:\s+|=)|"""
        r"""\bgh\s+repo\s+(?:clone|fork|view)\s+)["']?)"""
        rf"(?P<explicit>{REPOSITORY})"
        rf"|(?<![\w./-])(?P<issue>{REPOSITORY})(?=#\d)"
        rf"|(?<![\w./-])(?P<qualified>{alternatives(repositories)})(?![\w-]|\.[\w-])"
        rf"|(?<![\w/])(?:~/git/|/home/ubuntu/git/|/data/artifacts/)(?P<path>{REPO_BASENAME})"
        rf"|(?<![\w./-])(?P<prefix>{alternatives(prefixes)})-?\d+(?![\w/-])"
        rf"|(?<![\w./-])(?P<alias>{alternatives(aliases)})(?::p\d+)?(?![\w/-]|\.[\w-])",
        re.IGNORECASE,
    )

    def count(text, weights, weight):
        text = GH_SHORT_REPO.sub(r"\1--repo", text)
        for match in pattern.finditer(text):
            kind = match.lastgroup
            value = match[kind]
            if kind == "prefix":
                project = prefixes[value.lower()]
            elif kind == "alias":
                project = aliases[value.lower()]
            elif kind == "path":
                project = paths.get(value.lower().rstrip("."))
            else:
                value = value.lower().rstrip(".").removesuffix(".git")
                project = repositories.get(value.lower(), value)
            if project:
                weights[project] += weight

    return count


def input_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from input_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from input_strings(item)


def dispatcher_weights(events, split_dirs, project_map, relays):
    weights = {}
    direct_repos = set()
    files = defaultdict(set)
    for event in events:
        if Path(event.cwd) not in split_dirs:
            project = project_of(event)
            if re.fullmatch(REPOSITORY, project):
                direct_repos.add(project)
            continue
        weights[event] = Counter()
        if event.transcript is not None:
            files[event.transcript].add(event)

    count_references = project_matcher(project_map, direct_repos)
    for event, counts in weights.items():
        count_references(event.text, counts, 3)

    for path, pending in files.items():
        active = None
        seen_calls = set()
        seen_ids = set()
        seen_prompts = set()
        for record in records(
            path, lambda line: b'"user"' in line or b'"tool_use"' in line
        ):
            at = parse_ts(record.get("timestamp"))
            if at is None:
                continue
            if record.get("type") == "user":
                event = claude_event(record, path, at)
                if event is None or (event.identifier and event.identifier in seen_ids):
                    continue
                if event.identifier:
                    seen_ids.add(event.identifier)
                prompt = event.at, event.text
                if prompt in seen_prompts:
                    continue
                seen_prompts.add(prompt)
                if is_relay(event, relays):
                    continue
                active = weights[event] if event in pending else None
                pending.discard(event)
                seen_calls.clear()
                if active is None and not pending:
                    break
            elif (
                active is not None
                and record.get("type") == "assistant"
                and not record.get("isSidechain")
                and "agentName" not in record
            ):
                for block in (record.get("message") or {}).get("content") or []:
                    if not isinstance(block, dict) or block.get("type") != "tool_use":
                        continue
                    call_id = block.get("id")
                    if call_id:
                        if call_id in seen_calls:
                            continue
                        seen_calls.add(call_id)
                    for value in input_strings(block.get("input")):
                        count_references(value, active, 1)
    return weights


def allocate_duration(duration, weights):
    if not weights:
        return {UNASSIGNED_COORDINATION: duration}
    total_weight = sum(weights.values())
    portions = {
        project: divmod(duration * weight, total_weight)
        for project, weight in weights.items()
    }
    allocation = {project: portion for project, (portion, _) in portions.items()}
    remainder = duration - sum(allocation.values())
    order = sorted(portions, key=lambda project: (-portions[project][1], project))
    for project in order[:remainder]:
        allocation[project] += 1
    return {project: value for project, value in allocation.items() if value}


def split_intervals(events, start, end, zone, gap, project_for=None, coordination=None):
    totals = defaultdict(int)
    projects = defaultdict(lambda: defaultdict(int))
    dispatcher = defaultdict(lambda: defaultdict(int))
    for earlier, later in zip(events, events[1:]):
        if not timedelta(0) < later.at - earlier.at <= gap:
            continue
        cursor, stop = max(start, earlier.at), min(end, later.at)
        if cursor >= stop:
            continue
        weights = coordination.get(earlier) if coordination is not None else None
        project = project_for(earlier) if project_for and weights is None else None
        while cursor < stop:
            day = cursor.astimezone(zone).date()
            boundary = local_midnight(day + timedelta(days=1), zone)
            piece_end = min(stop, boundary)
            duration = (piece_end - cursor) // MICROSECONDS
            totals[day] += duration
            if weights is not None:
                for name, value in allocate_duration(duration, weights).items():
                    projects[day][name] += value
                    dispatcher[day][name] += value
            elif project is not None:
                projects[day][project] += duration
            cursor = piece_end
    return totals, projects, dispatcher


def hours(duration):
    return round(duration / HOUR, 2)


def seconds(duration):
    return duration / 1_000_000


def project_seconds(projects):
    return {
        name: seconds(value)
        for name, value in sorted(
            projects.items(), key=lambda item: (-item[1], item[0])
        )
    }


def report(
    year,
    month,
    zone,
    gap_min,
    standard_hours,
    include_codex,
    by_project,
    split_dirs=DEFAULT_SPLIT_DIRS,
    project_map=DEFAULT_PROJECT_MAP,
):
    first, last = month_start_days(year, month)
    start, end = local_midnight(first, zone), local_midnight(last, zone)
    gap = timedelta(minutes=gap_min)
    lower, upper = start - gap, end + gap

    def local_day(at):
        return at.astimezone(zone).date()

    # Source selection for the padding uses the entirety of its local dates.
    coverage_start = local_midnight(local_day(lower), zone)
    coverage_end = local_midnight(local_day(upper) + timedelta(days=1), zone)
    relay_start = coverage_start - timedelta(seconds=30)
    relays = defaultdict(list)
    transcript = list(
        deduplicate(
            scan_transcripts(
                sorted(Path(PROJECTS_ROOT).glob("*/*.jsonl")),
                coverage_end,
                relay_start,
                relays,
            )
        )
    )
    codex = list(
        deduplicate(
            scan_codex(
                sorted(Path(CODEX_SESSIONS_ROOT).rglob("*.jsonl")),
                upper,
                relay_start,
                coverage_end,
                relays,
                include_codex,
            )
        )
    )
    transcript = [
        event
        for event in transcript
        if event.at >= coverage_start and not is_relay(event, relays)
    ]
    transcript_days = {local_day(event.at) for event in transcript}
    history = [
        event
        for event in deduplicate(scan_history(Path(HISTORY_PATH), lower, upper))
        if local_day(event.at) not in transcript_days and not is_relay(event, relays)
    ]
    history_days = {local_day(event.at) for event in history}
    claude = sorted(
        [event for event in transcript if lower <= event.at < upper] + history,
        key=event_order,
    )
    codex = [
        event for event in codex if event.at >= lower and not is_relay(event, relays)
    ]
    merged = list(merge_tools(claude, codex))
    claude_time, _, _ = split_intervals(claude, start, end, zone, gap)
    codex_time, _, _ = split_intervals(codex, start, end, zone, gap)
    coordination = (
        dispatcher_weights(merged, split_dirs, project_map, relays)
        if by_project
        else None
    )
    total_time, daily_projects, daily_dispatcher = split_intervals(
        merged,
        start,
        end,
        zone,
        gap,
        project_of if by_project else None,
        coordination,
    )

    days = []
    all_projects = defaultdict(int)
    all_dispatcher = defaultdict(int)
    weekend_time = 0
    for offset in range((last - first).days):
        day = first + timedelta(days=offset)
        weekend = day.weekday() >= 5
        if weekend:
            weekend_time += total_time[day]
        source = "none"
        if day in transcript_days:
            source = "transcript"
        elif day in history_days:
            source = "history"
        row = {
            "date": day.isoformat(),
            "dow": DOW[day.weekday()],
            "weekend": weekend,
            "claude_source": source,
            "claude_hours": hours(claude_time[day]),
            "codex_hours": hours(codex_time[day]),
            "hours": hours(total_time[day]),
            "seconds": seconds(total_time[day]),
            "claude_seconds": seconds(claude_time[day]),
            "codex_seconds": seconds(codex_time[day]),
        }
        if by_project:
            projects = daily_projects[day]
            dispatcher = daily_dispatcher[day]
            row["project_seconds"] = project_seconds(projects)
            row["dispatcher_project_seconds"] = project_seconds(dispatcher)
            row["top_project"] = next(iter(row["project_seconds"]), None)
            for project, duration in projects.items():
                all_projects[project] += duration
            for project, duration in dispatcher.items():
                all_dispatcher[project] += duration
        days.append(row)
    workdays = sum(not row["weekend"] for row in days)
    limit = workdays * standard_hours
    total = sum(total_time.values())
    totals = {
        "total_seconds": seconds(total),
        "total_hours": hours(total),
        "claude_hours": hours(sum(claude_time.values())),
        "codex_hours": hours(sum(codex_time.values())),
        "weekend_hours": hours(weekend_time),
        "weekend_seconds": seconds(weekend_time),
        "workdays": workdays,
        "monthly_limit_hours": round(limit, 2),
        "overtime_hours": round(total / HOUR - limit, 2),
    }
    if by_project:
        totals["project_seconds"] = project_seconds(all_projects)
        totals["dispatcher_project_seconds"] = project_seconds(all_dispatcher)
    return {
        "year": year,
        "month": month,
        "timezone": str(zone),
        "gap_min": gap_min,
        "standard_hours_per_day": standard_hours,
        "codex_included": include_codex,
        "codex_human_events": sum(start <= event.at < end for event in codex),
        "history_fallback_days": [
            row["date"] for row in days if row["claude_source"] == "history"
        ],
        "days": days,
        "totals": totals,
    }


def print_report(result):
    print(
        f"=== {result['year']:04d}-{result['month']:02d} — hours report "
        f"({result['timezone']}, gap={result['gap_min']}min) ===\n"
    )
    print(f"{'Date':<12}{'Dow':<5}{'Claude':>8}  {'Src':<10}{'Codex':>7}{'Total':>8}")
    for row in result["days"]:
        flag = " (weekend)" if row["weekend"] else ""
        print(
            f"{row['date']:<12}{row['dow']:<5}{row['claude_hours']:>8.2f}  "
            f"{row['claude_source']:<10}{row['codex_hours']:>7.2f}{row['hours']:>8.2f}{flag}"
        )
    totals = result["totals"]
    print(f"\nClaude Code hours: {totals['claude_hours']:.2f}")
    print(f"Codex CLI hours:   {totals['codex_hours']:.2f}")
    print(
        f"Total hours:       {totals['total_hours']:.2f} (merged; per-tool hours overlap)"
    )
    print(f"Workdays (Mon-Fri): {totals['workdays']}")
    print(f"Monthly limit:     {totals['monthly_limit_hours']:.2f}")
    print(f"Overtime:          {totals['overtime_hours']:+.2f}")
    if "project_seconds" in totals:
        print("\nHours by project:")
        for project, duration in totals["project_seconds"].items():
            print(f"{duration / 3600:8.2f}  {project}")
    if result["history_fallback_days"]:
        dates = ", ".join(result["history_fallback_days"])
        print(f"\nIncomplete Claude input history used on: {dates}")
    if result["codex_included"] and not result["codex_human_events"]:
        print("\nNo verified human Codex input in the month.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--month", type=int, required=True, choices=range(1, 13))
    parser.add_argument(
        "--gap-min", type=int, default=30, help="Break threshold in minutes"
    )
    parser.add_argument(
        "--standard-hours", type=float, default=8, help="Norm per workday"
    )
    parser.add_argument(
        "--utc", action="store_true", help="Use UTC days instead of Europe/Warsaw"
    )
    parser.add_argument(
        "--by-project", action="store_true", help="Include per-project time"
    )
    parser.add_argument(
        "--split-dir",
        action="append",
        type=Path,
        metavar="PATH",
        help="Coordination working directory (repeatable, default: /home/ubuntu/git)",
    )
    parser.add_argument(
        "--project-map",
        type=Path,
        metavar="FILE",
        help="JSON object overriding dispatcher aliases and decision prefixes",
    )
    parser.add_argument("--json", action="store_true", help="Write JSON to stdout")
    parser.add_argument("--html", type=Path, help="Write a standalone HTML report")
    parser.add_argument(
        "--no-codex", action="store_true", help="Exclude Codex working time"
    )
    args = parser.parse_args()
    if not 1 <= args.year <= 9998 or args.gap_min < 0:
        parser.error("year must be in 1..9998 and the gap must be nonnegative")
    if not math.isfinite(args.standard_hours) or args.standard_hours < 0:
        parser.error("standard hours must be finite and nonnegative")
    split_dirs = (
        {path.expanduser().absolute() for path in args.split_dir}
        if args.split_dir
        else DEFAULT_SPLIT_DIRS
    )
    project_map = DEFAULT_PROJECT_MAP.copy()
    if args.project_map is not None:
        try:
            overrides = json.loads(args.project_map.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            parser.error(f"invalid project map: {error}")
        if not isinstance(overrides, dict) or any(
            not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]*", key)
            or not isinstance(value, str)
            or not re.fullmatch(REPOSITORY, value)
            for key, value in overrides.items()
        ):
            parser.error(
                "project map must be a JSON object mapping aliases to owner/repo"
            )
        project_map.update(overrides)
    result = report(
        args.year,
        args.month,
        UTC if args.utc else WARSAW,
        args.gap_min,
        args.standard_hours,
        not args.no_codex,
        args.by_project or args.html is not None,
        split_dirs,
        project_map,
    )
    if args.html is not None:
        from hours_html import render_html

        args.html.write_text(render_html(result), encoding="utf-8")
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print_report(result)


if __name__ == "__main__":
    main()
