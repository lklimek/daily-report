"""Synthetic log fixtures for the token usage report."""

# TODO: Re-run the repository-wide suite with python3-pptx and check its
# live GitHub expectations for dashpay/dash-evo-tool#535.

import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import token_usage as report


STAMP = "2026-11-28T00:08:00Z"


def write_log(root, name, records):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record) + "\n" for record in records))
    return path


def claude(message_id, request_id, output, stamp=STAMP, model="claude-test"):
    return {
        "type": "assistant",
        "timestamp": stamp,
        "cwd": "/workspace",
        "gitBranch": "feat/example",
        "perTurnEffort": "high",
        "requestId": request_id,
        "message": {
            "id": message_id,
            "model": model,
            "usage": {
                "input_tokens": 3,
                "cache_creation_input_tokens": 10,
                "cache_read_input_tokens": 15,
                "output_tokens": output,
            },
        },
    }


def codex(event_type, stamp=STAMP, **payload):
    return {"type": event_type, "timestamp": stamp, "payload": payload}


def usage(input_tokens, cached, output, reasoning):
    return dict(
        input_tokens=input_tokens,
        cached_input_tokens=cached,
        output_tokens=output,
        reasoning_output_tokens=reasoning,
        total_tokens=input_tokens + output,
    )


def count(total=None, last=None, stamp=STAMP):
    return codex(
        "event_msg",
        stamp,
        type="token_count",
        info={"total_token_usage": total, "last_token_usage": last},
    )


class TokenUsageTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def run_cli(self, *args):
        with (
            patch.object(report.Path, "home", return_value=self.root),
            patch.object(report.sys, "argv", ["token_usage.py", *args]),
            patch.object(report, "git_origin", return_value=None),
            redirect_stdout(StringIO()) as stdout,
        ):
            report.main()
        return stdout.getvalue()

    def test_group_by_agent_uses_claude_sidecars_and_codex_thread_origins(self):
        project = self.root / ".claude/projects/example"
        write_log(project, "main.jsonl", [claude("main", "r1", 1)])
        for agent, metadata in (
            ("named", '{"agentType": "plugin:builder"}'),
            ("missing", None),
            ("corrupt", "broken json"),
            ("empty", "{}"),
        ):
            transcript = write_log(
                project, f"main/subagents/agent-{agent}.jsonl", [claude(agent, "r", 2)]
            )
            if metadata is not None:
                transcript.with_suffix(".meta.json").write_text(metadata)
        codex_root = self.root / ".codex/sessions/2026/11/28"
        for name, metadata in (
            ("tui", {"source": "cli", "thread_source": "user"}),
            ("exec", {"originator": "codex_exec", "thread_source": "user"}),
            ("subagent", {"source": {"subagent": {"thread_spawn": {}}}}),
            ("guardian", {"thread_source": "guardian_review"}),
        ):
            write_log(
                codex_root,
                f"{name}.jsonl",
                [codex("session_meta", **metadata), count(last=usage(10, 5, 2, 1))],
            )

        result = json.loads(
            self.run_cli(
                "--since",
                "2026-11-28",
                "--until",
                "2026-11-29",
                "--group-by",
                "provider,agent",
                "--no-gh",
                "--json",
            )
        )

        rows = result["intervals"][0]["rows"]
        self.assertEqual(
            {(row["provider"], row["agent"]): row["total"] for row in rows},
            {
                ("anthropic", "(orchestrator)"): 29,
                ("anthropic", "plugin:builder"): 30,
                ("anthropic", "(subagent)"): 90,
                ("openai", "human_tui"): 12,
                ("openai", "codex_exec"): 12,
                ("openai", "subagent"): 12,
                ("openai", "guardian_review"): 12,
            },
        )
        unnamed = next(row for row in rows if row["agent"] == "(subagent)")
        self.assertEqual((unnamed["sessions"], unnamed["usage_events"]), (3, 3))

    def test_presentation_counts_in_range_usage_and_names_top_claude_agents(self):
        project = self.root / ".claude/projects/example"
        write_log(project, "main.jsonl", [claude("main", "r1", 0)])
        builder = write_log(
            project,
            "main/subagents/agent-1.jsonl",
            [
                claude("build", "r2", 1),
                claude("build", "r2", 6),
                claude("extra", "r3", 2),
            ],
        )
        builder.with_suffix(".meta.json").write_text('{"agentType": "plugin:builder"}')
        write_log(project, "main/subagents/agent-2.jsonl", [claude("anon", "r4", 4)])
        write_log(
            project, "late.jsonl", [claude("late", "r5", 2, "2026-11-28T23:00:00Z")]
        )
        write_log(
            self.root,
            ".codex/sessions/2026/11/28/rollout.jsonl",
            [codex("session_meta", source="cli"), count(last=usage(10, 5, 2, 1))],
        )

        summary = self.run_cli(
            "--since",
            "2026-11-28",
            "--until",
            "2026-11-29",
            "--format",
            "presentation",
            "--no-gh",
        )

        self.assertEqual(
            summary.splitlines(),
            [
                "4 sessions · 5 usage events · 136 tokens · 4 agent types",
                "Top: builder (1 session)",
            ],
        )

    def test_project_filter_matches_any_case_insensitive_term(self):
        for project in ("my-Example", "second", "ignored"):
            write_log(
                self.root,
                f".claude/projects/{project}/main.jsonl",
                [claude(project, "r", 1)],
            )
        write_log(
            self.root,
            ".codex/sessions/2026/11/28/rollout.jsonl",
            [
                codex("session_meta", cwd="/projects/Second"),
                count(last=usage(10, 5, 2, 1)),
            ],
        )

        result = json.loads(
            self.run_cli(
                "--since",
                "2026-11-28",
                "--until",
                "2026-11-29",
                "--projects",
                " example | SECOND ",
                "--group-by",
                "provider",
                "--format",
                "json",
                "--no-gh",
            )
        )

        totals = result["intervals"][0]["provider_totals"]
        self.assertEqual(totals["anthropic"]["total"], 58)
        self.assertEqual(totals["openai"]["total"], 12)

    def test_claude_dedupes_streaming_records_and_cross_file_copies(self):
        last_stamp = "2026-11-28T00:08:02Z"
        write_log(
            self.root,
            "project/main.jsonl",
            [
                {"type": "user", "timestamp": "2026-11-27T23:59:00Z"},
                claude("m1", "r1", 1),
                claude("m1", "r1", 9, last_stamp),
                claude("m1", "r2", 3),
                claude("error", "r3", 5, model="<synthetic>"),
                {"type": "assistant", "timestamp": STAMP, "message": {"usage": {}}},
            ],
        )
        write_log(
            self.root,
            "project/main/subagents/agent-1.jsonl",
            [claude("m1", "r1", 1), claude("m2", "r4", 5)],
        )

        entries, earliest = report.claude_usage(self.root)

        self.assertEqual(earliest, report.parse_time("2026-11-27T23:59:00Z"))
        self.assertEqual(sorted(item.tokens.output for item in entries), [3, 5, 9])
        final = next(item for item in entries if item.tokens.output == 9)
        self.assertEqual(final.timestamp, report.parse_time(last_stamp))
        self.assertEqual(final.tokens, report.Tokens(3, 10, 15, 9, 0))
        self.assertEqual(final.effort, "high")

    def test_codex_uses_deltas_across_turns_and_subtracts_cached_input(self):
        first = usage(100, 80, 20, 12)
        second = usage(130, 100, 30, 17)
        last_only = usage(30, 20, 10, 5)
        path = write_log(
            self.root,
            "rollout.jsonl",
            [
                codex("session_meta", cwd="/workspace", thread_source="subagent"),
                codex("turn_context", model="first", effort="high"),
                count(first, first),
                codex("turn_context", model="second", effort="low"),
                count(first, first, "2026-11-28T00:08:01Z"),
                count(second),
                count(last=last_only, stamp="2026-11-28T00:08:02Z"),
                count(last=last_only, stamp="2026-11-28T00:08:02Z"),
                count(usage(160, 120, 40, 22), last_only),
            ],
        )

        entries = list(report.codex_usage(path))

        self.assertEqual(
            [(entry.model, entry.effort, entry.tokens) for entry in entries],
            [
                ("first", "high", report.Tokens(20, 0, 80, 20, 12)),
                ("second", "low", report.Tokens(10, 0, 20, 10, 5)),
                ("second", "low", report.Tokens(10, 0, 20, 10, 5)),
            ],
        )
        self.assertEqual([entry.tokens.total for entry in entries], [120, 40, 40])
        self.assertEqual({entry.origin for entry in entries}, {"subagent"})

    def test_codex_resumed_counter_does_not_charge_inherited_usage(self):
        inherited = usage(900, 500, 21, 5)
        latest_call = usage(10, 5, 1, 0)
        path = write_log(
            self.root,
            "rollout.jsonl",
            [
                codex("session_meta", originator="codex_exec"),
                codex("turn_context", model="test", effort="high"),
                count(inherited, latest_call),
                count(usage(910, 505, 22, 5), latest_call),
                count(usage(15, 10, 2, 1), usage(15, 10, 2, 1)),
            ],
        )

        entries = list(report.codex_usage(path))

        self.assertEqual([entry.tokens.total for entry in entries], [11, 11, 17])
        self.assertEqual({entry.origin for entry in entries}, {"codex_exec"})

    def test_resumed_codex_counter_can_start_with_last_usage_only(self):
        earlier = usage(8, 0, 0, 0)
        recent = usage(7, 0, 0, 0)
        path = write_log(
            self.root,
            "rollout.jsonl",
            [
                codex("turn_context", model="test"),
                count(last=earlier),
                count(usage(1000, 0, 0, 0), recent, "2026-11-28T00:08:01Z"),
                count(usage(1002, 0, 0, 0)),
            ],
        )

        entries = list(report.codex_usage(path))

        self.assertEqual([entry.tokens.total for entry in entries], [8, 7, 2])

    def test_codex_dedupes_a_timestamped_event_with_or_without_cumulative_usage(self):
        recent = usage(7, 0, 0, 0)
        total = usage(1000, 0, 0, 0)
        for copies in (
            [count(total, recent), count(last=recent)],
            [count(last=recent), count(total, recent)],
        ):
            path = write_log(self.root, "rollout.jsonl", copies)
            with self.subTest(copies=copies):
                self.assertEqual(
                    [entry.tokens.total for entry in report.codex_usage(path)], [7]
                )

    def test_warsaw_timestamp_out_of_range_is_a_value_error(self):
        for stamp in ("0001-01-01", "9999-12-31T23:59:59Z"):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                report.parse_time(stamp)

    def test_codex_dedupes_last_usage_when_the_cumulative_counter_resets(self):
        first = usage(7, 0, 0, 0)
        after_reset = usage(8, 0, 0, 0)
        later = "2026-11-28T00:08:01Z"
        for last in (after_reset, None):
            with self.subTest(last=last):
                path = write_log(
                    self.root,
                    "rollout.jsonl",
                    [
                        count(usage(1000, 0, 0, 0), first),
                        count(last=after_reset, stamp=later),
                        count(after_reset, last, later),
                    ],
                )
                self.assertEqual(
                    [entry.tokens.total for entry in report.codex_usage(path)], [7, 8]
                )

    def test_intervals_are_half_open_and_top_keeps_full_totals(self):
        start, split, end = map(
            report.parse_time,
            ["2026-11-28", "2026-11-28T01:08+01:00", "2026-11-29"],
        )
        entries = [
            report.Entry(
                timestamp, "anthropic", report.Tokens(output=amount), model=model
            )
            for timestamp, model, amount in (
                (start, "a", 2),
                (start, "b", 5),
                (split, "a", 13),
                (end, "a", 17),
            )
        ]

        result = report.aggregate(
            entries, [start, split, end], ("day", "model"), ("anthropic",), 1, False
        )

        before, after = result
        self.assertEqual(before["rows"][0]["model"], "b")
        self.assertEqual(before["rows"][0]["day"], "2026-11-28")
        self.assertEqual(before["provider_totals"]["anthropic"]["total"], 7)
        self.assertEqual(after["provider_totals"]["anthropic"]["total"], 13)
        self.assertEqual(after["coverage"]["anthropic"]["effort_missing_pct"], 100)

    def test_pr_lookup_is_cached_and_failure_preserves_repository(self):
        timestamp = report.parse_time(STAMP)
        entries = [
            report.Entry(
                timestamp,
                "openai",
                report.Tokens(output=3),
                cwd="/workspace",
                branch="feat/example",
            )
        ] * 2
        with patch.object(
            report,
            "run_command",
            side_effect=["git@github.com:owner/repo.git", "{}", None],
        ) as run:
            (result,) = report.aggregate(
                entries,
                [timestamp, report.parse_time("2026-11-29")],
                ("repo", "pr"),
                ("openai",),
                None,
                True,
            )
        self.assertEqual(run.call_count, 3)
        self.assertEqual(result["rows"][0]["repo"], "owner/repo")
        self.assertIsNone(result["rows"][0]["pr"])
        self.assertEqual(result["coverage"]["openai"]["pr_lookup_failed_tokens"], 6)

    def test_html_cli_renders_full_rows_and_daily_provider_series(self):
        write_log(
            self.root,
            ".claude/projects/example/main.jsonl",
            [claude("m", "r", 9, model="Claude <test>")],
        )
        write_log(
            self.root,
            ".codex/sessions/2026/11/28/rollout.jsonl",
            [codex("turn_context", model="Codex test"), count(last=usage(10, 5, 3, 1))],
        )
        destination = self.root / "usage.html"
        args = [
            "token_usage.py",
            "--since",
            "2026-11-28",
            "--until",
            "2026-11-29",
            "--split-at",
            "2026-11-28T01:07:59.250+01:00",
            "--group-by",
            "provider",
            "--top",
            "1",
            "--json",
            "--html",
            str(destination),
        ]
        with (
            patch.object(report.Path, "home", return_value=self.root),
            patch.object(report.sys, "argv", args),
            patch.object(
                report,
                "git_origin",
                side_effect=lambda cwd: "owner/repo" if cwd else None,
            ),
            patch.object(report, "default_branch", return_value="trunk"),
            patch.object(
                report,
                "find_prs",
                return_value=(
                    [({"number": 1160, "title": "Stack <child>"}, [(None, None)])],
                    "matched",
                ),
            ),
            redirect_stdout(StringIO()) as stdout,
        ):
            report.main()

        self.assertEqual(len(json.loads(stdout.getvalue())["intervals"][1]["rows"]), 1)
        document = destination.read_text(encoding="utf-8")
        for expected in (
            "<svg",
            'data-metric="total"',
            'data-metric="uncached"',
            "37 tokens · Anthropic",
            "13 tokens · OpenAI",
            "22 tokens · Anthropic",
            "8 tokens · OpenAI",
            "Claude &lt;test&gt;",
            "Codex test",
            'href="https://github.com/owner/repo/pull/1160"',
            "Stack &lt;child&gt;",
            "2026-11-28T01:07:59.250000+01:00",
            "2026-11-28 01:07:59.250000+01:00",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, document)

    def branch_report(self, commands, usage):
        entries = [
            report.Entry(
                report.parse_time(stamp),
                "openai",
                report.Tokens(output=amount),
                branch=branch,
                recorded_url="https://github.com/dashpay/dash-evo-tool",
            )
            for branch, stamp, amount in usage
        ]
        with patch.object(report, "run_command", side_effect=commands) as run:
            (result,) = report.aggregate(
                entries,
                [report.parse_time("2026-11-01"), report.parse_time("2026-11-30")],
                ("pr",),
                ("openai",),
                None,
                True,
            )
        totals = {
            row["pr"]["number"] if row["pr"] else None: row["total"]
            for row in result["rows"]
        }
        return totals, result["coverage"]["openai"], run

    def test_integration_branches_never_get_a_pr(self):
        branches = (
            "main",
            "master",
            "dev",
            "develop",
            "release/1.0",
            "v1-dev",
            "v1.0-dev",
            "v1.2.3-dev",
            "trunk",
        )

        def commands(args):
            if args[:3] == ["gh", "repo", "view"]:
                return '{"defaultBranchRef":{"name":"trunk"}}'
            return '[{"number":453,"title":"v1.0-dev to master"}]'

        totals, _, run = self.branch_report(
            commands, [(branch, STAMP, 1) for branch in branches]
        )

        self.assertEqual(totals, {None: len(branches)})
        self.assertEqual(run.call_count, 1)

    def test_stacked_parent_gets_its_own_pr(self):
        def commands(args):
            if "--base=feat/stack" in args and base_state in args:
                return '[{"number":456}]'
            if "--head=feat/stack" in args:
                return '[{"number":455,"title":"Parent change"}]'
            return "[]"

        for base_state in ("open", "merged"):
            with self.subTest(base_state=base_state):
                totals, _, _ = self.branch_report(commands, [("feat/stack", STAMP, 1)])
                self.assertEqual(totals, {455: 1})

    def test_reused_branch_requires_one_pr_open_at_usage_timestamp(self):
        candidates = [
            dict(
                number=1,
                title="First",
                state="CLOSED",
                createdAt="2026-11-02T00:00:00Z",
                closedAt="2026-11-06T00:00:00Z",
            ),
            dict(
                number=2,
                title="Second",
                state="MERGED",
                createdAt="2026-11-06T00:00:00Z",
                closedAt="2026-11-08T00:00:00Z",
            ),
            dict(
                number=3,
                title="Third",
                state="OPEN",
                createdAt="2026-11-10T00:00:00Z",
                closedAt=None,
            ),
            dict(
                number=4,
                title="Overlap",
                state="OPEN",
                createdAt="2026-11-12T00:00:00Z",
                closedAt=None,
            ),
        ]

        def commands(args):
            if args[:2] == ["gh", "api"]:
                if any("/issues/1/events" in arg for arg in args):
                    return (
                        "closed\t2026-11-04T00:00:00Z\nreopened\t2026-11-05T00:00:00Z"
                    )
                return ""
            return json.dumps(candidates) if "--head=feat/reused" in args else "[]"

        usage = [
            ("feat/reused", f"2026-11-{day}T00:00:00Z", amount)
            for day, amount in (
                ("01", 1),
                ("02", 2),
                ("04", 64),
                ("05", 128),
                ("06", 4),
                ("08", 8),
                ("10", 16),
                ("12", 32),
            )
        ]
        totals, coverage, run = self.branch_report(commands, usage)

        self.assertEqual(totals, {1: 130, 2: 4, 3: 16, None: 105})
        self.assertEqual(coverage["pr_ambiguous_tokens"], 32)
        self.assertEqual(
            sum("--head=feat/reused" in call.args[0] for call in run.call_args_list), 1
        )

    def test_reused_branch_checks_candidates_beyond_first_page(self):
        def commands(args):
            if args[:2] == ["gh", "api"]:
                return ""
            if "--head=feat/reused" not in args:
                return "[]"
            limit = int(args[args.index("--limit") + 1])
            candidates = [
                dict(
                    number=number,
                    title="Older",
                    state="CLOSED",
                    createdAt="2025-01-01T00:00:00Z",
                    closedAt="2025-02-01T00:00:00Z",
                )
                for number in range(1, 101)
            ]
            candidates.append(
                dict(
                    number=101,
                    title="Current",
                    state="OPEN",
                    createdAt="2026-11-01T00:00:00Z",
                )
            )
            return json.dumps(candidates[:limit])

        totals, _, _ = self.branch_report(commands, [("feat/reused", STAMP, 1)])

        self.assertEqual(totals, {101: 1})
