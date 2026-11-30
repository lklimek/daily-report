import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import compute_hours as hours
from hours_html import project_ranking


class MonthlyHoursTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.claude = self.root / "projects"
        self.codex = self.root / "sessions"
        self.history = self.root / "history.jsonl"
        paths = patch.multiple(
            hours,
            PROJECTS_ROOT=str(self.claude),
            CODEX_SESSIONS_ROOT=str(self.codex),
            HISTORY_PATH=str(self.history),
        )
        paths.start()
        self.addCleanup(paths.stop)

    def write(self, path, records):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(record) + "\n" for record in records))

    def user(self, time, text, cwd="/work/A", **extra):
        return {
            "timestamp": time + "Z",
            "type": "user",
            "message": {"content": text},
            "cwd": cwd,
            **extra,
        }

    def assistant(self, time, *blocks):
        return {
            "timestamp": time + "Z",
            "type": "assistant",
            "message": {"content": blocks},
        }

    def response(self, time, text, message_id, kinds=("user.text",)):
        return {
            "timestamp": time + "Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "id": message_id,
                "content": [{"type": "input_text", "text": text}],
                "internal_chat_message_metadata_passthrough": {
                    "content_item_kinds": kinds
                },
            },
        }

    def rollout(
        self, path, events, source="user", originator="codex-tui", cwd="/work/B"
    ):
        meta = {
            "type": "session_meta",
            "payload": {
                "thread_source": source,
                "originator": originator,
                "cwd": cwd,
            },
        }
        self.write(self.codex / path, [meta, *events])

    def run_report(self, *args, year=2026, month=11):
        command = [
            "compute_hours.py",
            "--year",
            str(year),
            "--month",
            str(month),
            "--json",
            *args,
        ]
        output = io.StringIO()
        with patch.object(sys, "argv", command), redirect_stdout(output):
            hours.main()
        return json.loads(output.getvalue())

    def test_timezone_midnight_and_neighboring_months(self):
        self.write(
            self.claude / "A/a.jsonl",
            [
                self.user("2026-10-31T22:50:00", "Before local month"),
                self.user("2026-10-31T23:10:00", "After local midnight"),
                self.user("2026-11-01T23:00:00", "Monday midnight"),
                self.user("2026-11-30T22:50:00", "Before December"),
                self.user("2026-11-30T23:10:00", "December"),
            ],
        )
        warsaw = self.run_report()
        utc = self.run_report("--utc")
        self.assertEqual(warsaw["timezone"], "Europe/Warsaw")
        self.assertEqual(warsaw["days"][0]["seconds"], 600)
        self.assertEqual(warsaw["days"][-1]["seconds"], 600)
        self.assertEqual(utc["days"][0]["seconds"], 0)
        self.assertEqual(utc["days"][-1]["seconds"], 1200)

    def test_standalone_and_merged_across_days_tools_and_exact_gap(self):
        self.write(
            self.claude / "A/a.jsonl",
            [
                self.user("2026-11-10T22:50:00", "Claude start"),
                self.user("2026-11-11T00:00:01", "Claude singleton"),
            ],
        )
        self.rollout(
            "2026/11/10/session.jsonl",
            [
                self.response("2026-11-10T23:00:00", "Codex start", "b"),
                self.response("2026-11-10T23:30:00", "Codex end", "c"),
            ],
        )
        data = self.run_report("--by-project")
        tuesday, wednesday = data["days"][9:11]
        self.assertEqual((tuesday["seconds"], wednesday["seconds"]), (600, 1800))
        self.assertEqual(wednesday["project_seconds"], {"/work/B": 1800})
        self.assertEqual(data["totals"]["claude_hours"], 0)
        self.assertEqual(data["totals"]["codex_hours"], 0.5)
        self.assertEqual(data["totals"]["total_seconds"], 2400)
        self.assertEqual(
            data["totals"]["project_seconds"], {"/work/A": 600, "/work/B": 1800}
        )

    def test_claude_filters_machine_turns_including_herdr(self):
        self.write(
            self.claude / "A/a.jsonl",
            [
                self.user("2026-11-12T10:00:00", "Start"),
                self.user(
                    "2026-11-12T10:10:00",
                    "[DISPATCH] do this",
                    origin={"kind": "human"},
                ),
                self.user("2026-11-12T10:11:00", "[DISPATCH from pane w6] onboarding"),
                self.user(
                    "2026-11-12T10:12:00",
                    "<local-command-stdout>Done</local-command-stdout>",
                ),
                self.user(
                    "2026-11-12T10:13:00", "Machine compaction", isCompactSummary=True
                ),
                self.user("2026-11-12T10:14:00", "Injected metadata", isMeta=True),
                self.user("2026-11-12T10:15:00", "Peer", origin={"kind": "peer"}),
                self.user(
                    "2026-11-12T10:16:00", "Done", origin={"kind": "task-notification"}
                ),
                self.user("2026-11-12T10:20:00", "Named agent", agentName="worker"),
                self.user("2026-11-12T10:21:00", "Sidechain", isSidechain=True),
                self.user(
                    "2026-11-12T10:22:00",
                    [
                        {
                            "type": "text",
                            "text": "<command-name>/compact</command-name>\n<command-args>Keep: current assignment, open decision IDs</command-args>",
                        }
                    ],
                ),
                self.user("2026-11-12T10:31:01", "End"),
            ],
        )
        self.write(
            self.claude / "A/a/subagents/agent-worker.jsonl",
            [
                self.user("2026-11-12T10:18:00", "Delegated without marker"),
            ],
        )
        self.assertEqual(self.run_report()["days"][11]["hours"], 0)

    def test_history_precedence_and_sources(self):
        self.write(
            self.claude / "A/a.jsonl",
            [
                self.user("2026-11-01T23:00:00", "Local November 2"),
                self.user("2026-11-02T10:05:00", "Transcript start"),
                self.user("2026-11-02T10:10:00", "Transcript end"),
                self.user("2026-11-03T10:02:00", "Filtered", isMeta=True),
            ],
        )
        entries = []
        for day, minutes, text in [
            (2, 0, "History check"),
            (2, 30, "Ignored on transcript day"),
            (3, 0, "Fallback start"),
            (3, 5, "Fallback end"),
            (3, 15, "[DISPATCH] automated"),
        ]:
            entries.append(
                {
                    "timestamp": int(
                        hours.parse_ts(
                            f"2026-11-{day:02d}T10:{minutes:02d}:00Z"
                        ).timestamp()
                        * 1000
                    ),
                    "display": text,
                    "project": "/work/H",
                }
            )
        self.write(self.history, entries)
        rows = self.run_report()["days"]
        self.assertEqual(
            [r["claude_source"] for r in rows[:4]],
            ["none", "transcript", "history", "none"],
        )
        self.assertEqual([r["seconds"] for r in rows[:4]], [0, 300, 300, 0])

    def test_replayed_ids_and_same_instant_across_tools(self):
        self.write(
            self.claude / "A/a.jsonl",
            [
                self.user("2026-11-12T10:00:00", "Claude original", uuid="claude-id"),
                self.user("2026-11-12T10:20:00", "A common prompt"),
            ],
        )
        self.write(
            self.claude / "A/fork.jsonl",
            [
                self.user("2026-11-12T10:31:00", "Claude original", uuid="claude-id"),
            ],
        )
        self.rollout(
            "2026/10/10/original.jsonl",
            [
                self.response("2026-10-10T10:00:00", "Historical", "past"),
                self.response("2026-11-12T10:20:00", "A common prompt", "codex-id"),
            ],
        )
        self.rollout(
            "2026/11/12/fork.jsonl",
            [
                self.response("2026-11-12T10:32:00", "Historical", "past"),
                self.response("2026-11-12T10:33:00", "A common prompt", "codex-id"),
                self.response("2026-11-12T10:42:00", "Distinct", "new"),
            ],
        )
        data = self.run_report("--by-project")
        day = data["days"][11]
        self.assertEqual(day["seconds"], 2520)
        self.assertEqual(day["project_seconds"], {"/work/A": 2520})
        self.assertEqual(day["codex_hours"], 0.37)

    def test_codex_excludes_agent_origin_and_injected_context(self):
        for index, (source, originator) in enumerate(
            [
                ("subagent", "codex-tui"),
                ("guardian_review", "codex-tui"),
                ("user", "codex_exec"),
                ("user", "Claude Code"),
            ]
        ):
            self.rollout(
                f"2026/11/10/agent-{index}.jsonl",
                [
                    self.response(
                        "2026-11-10T10:15:00", "Agent request", "agent-" + str(index)
                    ),
                ],
                source,
                originator,
            )
        self.rollout(
            "2026/11/10/user.jsonl",
            [
                self.response("2026-11-10T10:00:00", "Start", "start"),
                self.response(
                    "2026-11-10T10:12:00",
                    "AGENTS instructions",
                    "injected",
                    ("agents_md.instructions",),
                ),
                self.response("2026-11-10T10:13:00", "[DISPATCH] job", "dispatch"),
                self.response("2026-11-10T10:31:00", "End", "end"),
            ],
        )
        self.assertEqual(self.run_report()["days"][9]["hours"], 0)

    def test_codex_creation_time_survives_missing_original_rollout(self):
        replay = self.response("2026-11-12T10:20:00", "Replay", "lost-original")
        fields = replay["payload"]["internal_chat_message_metadata_passthrough"]
        fields["create_time"] = hours.parse_ts("2026-10-01T10:00:00Z").timestamp()
        self.rollout(
            "2026/11/12/fork.jsonl",
            [
                self.response("2026-11-12T10:00:00", "Start", "start"),
                replay,
                self.response("2026-11-12T10:35:00", "End", "end"),
            ],
        )
        self.assertEqual(self.run_report()["days"][11]["seconds"], 0)

    def test_literal_herdr_prompt_is_machine_input_in_another_pane(self):
        self.write(
            self.claude / "A/sender.jsonl",
            [
                {
                    "type": "assistant",
                    "timestamp": "2026-11-12T10:15:00Z",
                    "sessionId": "sender",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "input": {
                                    "command": """herdr agent prompt pane 'Continue the build'"""
                                },
                            }
                        ]
                    },
                }
            ],
        )
        self.write(
            self.claude / "A/recipient.jsonl",
            [
                self.user("2026-11-12T10:00:00", "Start", sessionId="recipient"),
                self.user(
                    "2026-11-12T10:15:01", "Continue the build", sessionId="recipient"
                ),
                self.user("2026-11-12T10:31:00", "End", sessionId="recipient"),
            ],
        )
        self.assertEqual(self.run_report()["days"][11]["seconds"], 0)

    def test_project_origin_and_html_escape(self):
        self.write(
            self.claude / "A/a.jsonl",
            [
                self.user("2026-11-12T10:00:00", "Start", cwd="/work/A"),
                self.user(
                    "2026-11-12T10:03:00", "Project with no repo", cwd="/work/<script>"
                ),
                self.user("2026-11-12T10:10:00", "End"),
            ],
        )
        html_path = self.root / "report.html"
        with patch.object(
            hours,
            "current_origin",
            side_effect=lambda cwd: (
                "git@example.test:owner/project.git" if cwd == "/work/A" else ""
            ),
        ):
            data = self.run_report("--html", str(html_path), "--no-codex")
        self.assertEqual(
            data["totals"]["project_seconds"],
            {
                "owner/project": 180,
                "/work/<script>": 420,
            },
        )
        content = html_path.read_text()
        self.assertIn('<html lang="pl">', content)
        self.assertIn("/work/&lt;script&gt;", content)
        self.assertNotIn("/work/<script>", content)
        self.assertEqual(content.count("<tr"), 31)

    def test_neighbor_date_uses_full_day_for_source_precedence(self):
        self.write(
            self.claude / "A/a.jsonl",
            [
                self.user("2026-10-31T11:00:00", "Transcript in October"),
                self.user("2026-10-31T23:05:00", "Lone event in November"),
            ],
        )
        self.write(
            self.history,
            [
                {
                    "timestamp": int(
                        hours.parse_ts("2026-10-31T22:55:00Z").timestamp() * 1000
                    ),
                    "display": "History from October",
                    "project": "/work/H",
                }
            ],
        )
        self.assertEqual(self.run_report()["days"][0]["seconds"], 0)
        self.assertEqual(self.run_report(month=10)["days"][-1]["seconds"], 0)

    def test_dispatcher_weights_prompt_references_more_than_tool_inputs(self):
        self.write(
            self.claude / "A/dispatch.jsonl",
            [
                self.user("2026-11-12T10:00:00", "DE3 i det2", cwd="/home/ubuntu/git"),
                self.assistant(
                    "2026-11-12T10:00:30",
                    {
                        "type": "tool_use",
                        "input": {
                            "command": (
                                "herdr agent prompt w6W:p3 'Continue'\n"
                                "gh pr view 123 --repo dashpay/tenderdash\n"
                                "stream-status.py show td-ci"
                            ),
                        },
                    },
                    {"type": "text", "text": "plat plat plat"},
                ),
                self.user("2026-11-12T10:01:30", "End"),
            ],
        )
        html = self.root / "report.html"
        data = self.run_report("--html", str(html))
        expected = {"dashpay/dash-evo-tool": 60, "dashpay/tenderdash": 30}
        for row in (data["totals"], data["days"][11]):
            self.assertEqual(row["project_seconds"], expected)
            self.assertEqual(row["dispatcher_project_seconds"], expected)
        self.assertIn("w tym z dyspozytora", html.read_text())

    def test_dispatcher_tool_window_uses_the_same_file_and_next_local_prompt(self):
        start = "2026-11-12T10:00:00"
        split_dir = "/home/ubuntu/git"
        self.write(
            self.claude / "A/dispatch.jsonl",
            [
                self.assistant(
                    "2026-11-12T09:59:59",
                    {
                        "type": "tool_use",
                        "input": {"command": "stream-status.py show cl"},
                    },
                ),
                self.user(start, "Continue", cwd=split_dir, sessionId="shared"),
                self.assistant(
                    "2026-11-12T10:02:00",
                    {"type": "tool_use", "input": {"file_path": "~/git/platform/sub"}},
                    {
                        "type": "tool_use",
                        "input": {
                            "command": (
                                "ls /data/artifacts/tenderdash/2026-11-12; "
                                "gh pr view https://github.com/lklimek/claudius/pull/123"
                            ),
                        },
                    },
                ),
                self.user("2026-11-12T10:03:00", "TD123", sessionId="shared"),
                self.assistant(
                    "2026-11-12T10:03:01",
                    {
                        "type": "tool_use",
                        "input": {"command": "stream-status.py show td"},
                    },
                ),
            ],
        )
        self.write(
            self.claude / "B/other.jsonl",
            [
                self.user(
                    "2026-11-12T10:01:00", "Check", cwd="/work/B", sessionId="shared"
                ),
                self.assistant(
                    "2026-11-12T10:01:30",
                    {
                        "type": "tool_use",
                        "input": {"command": "stream-status.py show det"},
                    },
                ),
            ],
        )
        total = self.run_report("--by-project")["totals"]
        expected = {
            "dashpay/platform": 20,
            "dashpay/tenderdash": 20,
            "lklimek/claudius": 20,
        }
        self.assertEqual(total["project_seconds"], {**expected, "/work/B": 120})
        self.assertEqual(total["dispatcher_project_seconds"], expected)

    def test_dispatcher_tool_inputs_after_a_duplicate_prompt(self):
        prompt = self.user(
            "2026-11-12T10:00:00", "Continue", cwd="/home/ubuntu/git", uuid="duplicate"
        )
        self.write(
            self.claude / "A/dispatch.jsonl",
            [
                prompt,
                prompt,
                self.assistant(
                    "2026-11-12T10:00:30",
                    {
                        "type": "tool_use",
                        "input": {"command": "stream-status.py show td-ci"},
                    },
                ),
                self.user("2026-11-12T10:01:00", "End"),
            ],
        )
        total = self.run_report("--by-project")["totals"]
        self.assertEqual(
            total["dispatcher_project_seconds"], {"dashpay/tenderdash": 60}
        )

    def test_dispatcher_explicit_unknown_repo_references_ignore_case(self):
        self.write(
            self.claude / "A/dispatch.jsonl",
            [
                self.user(
                    "2026-11-12T10:00:00",
                    "lklimek/Unknown ACME/Widget#7",
                    cwd="/home/ubuntu/git",
                ),
                self.assistant(
                    "2026-11-12T10:00:03",
                    {
                        "type": "tool_use",
                        "input": {
                            "command": (
                                'gh pr create --title "Fix PL3" -R Acme/Widget; '
                                "gh repo clone acme/WIDGET"
                            )
                        },
                    },
                ),
                self.user("2026-11-12T10:01:00", "End"),
            ],
        )
        total = self.run_report("--by-project")["totals"]
        self.assertEqual(
            total["dispatcher_project_seconds"],
            {"acme/widget": 50, "dashpay/platform": 10},
        )

    def test_dispatcher_custom_dirs_mapping_and_unassigned_bucket(self):
        self.write(
            self.claude / "A/dispatch.jsonl",
            [
                self.user("2026-11-12T10:00:00", "DE7", cwd="/coord/one"),
                self.user(
                    "2026-11-12T10:01:00",
                    "platform development and #123",
                    cwd="/coord/two",
                ),
                self.user("2026-11-12T10:02:00", "End"),
            ],
        )
        mapping = self.root / "project-map.json"
        mapping.write_text(json.dumps({"DE": "new/repo"}))
        total = self.run_report(
            "--by-project",
            "--split-dir",
            "/coord/one/",
            "--split-dir",
            "/coord/two",
            "--project-map",
            str(mapping),
        )["totals"]
        expected = {"new/repo": 60, "koordynacja (nieprzypisane)": 60}
        self.assertEqual(total["project_seconds"], expected)
        self.assertEqual(total["dispatcher_project_seconds"], expected)

    def test_dispatcher_allocations_preserve_exact_time_across_midnight(self):
        cwd = "/home/ubuntu/git"
        self.write(
            self.claude / "A/dispatch.jsonl",
            [
                self.user("2026-11-12T22:59:59.999999", "det TD2 PL1", cwd=cwd),
                self.user("2026-11-12T23:00:00.000002", "End"),
            ],
        )
        data = self.run_report("--by-project")
        first, second = data["days"][11:13]
        self.assertEqual(first["project_seconds"], {"dashpay/dash-evo-tool": 0.000001})
        self.assertEqual(
            second["project_seconds"],
            {"dashpay/dash-evo-tool": 0.000001, "dashpay/platform": 0.000001},
        )
        for row in (first, second, data["totals"]):
            self.assertEqual(
                sum(Decimal(str(value)) for value in row["project_seconds"].values()),
                Decimal(str(row.get("seconds", row.get("total_seconds")))),
            )

    def test_dispatcher_html_shows_small_project_shares_in_monthly_ranking(self):
        projects = {f"owner/repo-{index}": 3600 for index in range(13)}
        html = project_ranking(projects, {"owner/repo-12": 1800})
        self.assertIn("owner/repo-12\n1,00 h (w tym z dyspozytora 0,50 h)", html)

    def test_codex_sender_of_unmarked_herdr_prompt(self):
        self.rollout(
            "2026/11/12/sender.jsonl",
            [
                {
                    "timestamp": "2026-11-12T10:15:00Z",
                    "type": "response_item",
                    "payload": {
                        "type": "function_call",
                        "name": "exec_command",
                        "call_id": "call1",
                        "arguments": json.dumps(
                            {"cmd": "herdr agent prompt pane 'Run the build'"}
                        ),
                    },
                }
            ],
            originator="codex_exec",
        )
        self.write(
            self.claude / "A/a.jsonl",
            [
                self.user("2026-11-12T10:00:00", "Start"),
                self.user("2026-11-12T10:15:01", "Run the build"),
                self.user("2026-11-12T10:31:00", "End"),
            ],
        )
        self.assertEqual(self.run_report()["days"][11]["seconds"], 0)

        self.assertEqual(self.run_report("--no-codex")["days"][11]["seconds"], 0)

    def test_teammate_envelope_after_prefix_is_excluded(self):
        self.write(
            self.claude / "A/a.jsonl",
            [
                self.user("2026-11-12T10:00:00", "Start"),
                self.user(
                    "2026-11-12T10:15:00",
                    'Prefix\n<teammate-message teammate_id="worker">Run</teammate-message>',
                ),
                self.user("2026-11-12T10:31:00", "End"),
            ],
        )
        self.assertEqual(self.run_report()["days"][11]["seconds"], 0)

    def test_json_property_order_is_immaterial(self):
        middle = self.response("2026-11-12T10:15:00", "Middle" * 100, "mid")
        payload = middle["payload"]
        middle["payload"] = {"content": payload["content"], **payload}
        self.rollout(
            "2026/11/12/order.jsonl",
            [
                self.response("2026-11-12T10:00:00", "Start", "start"),
                middle,
                self.response("2026-11-12T10:31:00", "End", "end"),
            ],
        )
        self.assertEqual(self.run_report()["days"][11]["seconds"], 1860)

    def test_recorded_origin_survives_reused_directory(self):
        self.write(
            self.codex / "2026/11/12/session.jsonl",
            [
                {
                    "type": "session_meta",
                    "payload": {
                        "thread_source": "user",
                        "originator": "codex-tui",
                        "cwd": "/work/B",
                        "git": {"repository_url": "git@example.test:original/repo.git"},
                    },
                },
                self.response("2026-11-12T10:00:00", "Start", "start"),
                self.response("2026-11-12T10:05:00", "End", "end"),
            ],
        )
        with patch.object(
            hours, "current_origin", return_value="https://example.test/other/repo"
        ):
            self.assertEqual(
                self.run_report("--by-project")["totals"]["project_seconds"],
                {"original/repo": 300},
            )

    def test_cross_tool_distinct_timestamps_are_distinct_inputs(self):
        self.write(self.claude / "A/a.jsonl", [self.user("2026-11-12T10:00:00", "OK")])
        self.rollout(
            "2026/11/12/session.jsonl",
            [
                self.response("2026-11-12T10:00:00.900", "OK", "separate"),
                self.response("2026-11-12T10:30:00.900", "End", "end"),
            ],
        )
        self.assertEqual(self.run_report()["days"][11]["seconds"], 1800.9)

    def test_dst_uses_elapsed_time(self):
        self.write(
            self.claude / "A/a.jsonl",
            [
                self.user("2026-10-25T00:50:00", "02:50 CEST"),
                self.user("2026-10-25T01:10:00", "02:10 CET"),
            ],
        )
        self.assertEqual(self.run_report(month=10)["days"][24]["seconds"], 1200)


if __name__ == "__main__":
    unittest.main()
