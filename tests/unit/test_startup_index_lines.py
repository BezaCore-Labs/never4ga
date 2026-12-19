"""The startup index is read in full by every session, so each line is short.

What a line repeats on every item, the index says once. What a reader acts on
stays on the line: a body too large ever to fit is a document to fix, and is
marked where it is listed (core/07 section 10). The JSON keeps every field; only
the human form is folded.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from never4ga.cli import _context_summary

DECISION_ID = "01a24e79-382e-7679-80d9-612d957bebc1"
LARGE_ID = "01a24e25-b2aa-778c-adab-444338ff6a23"


def item(title: str, category: str = "decision", **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "category": category,
        "title": title,
        "reason": {"code": "metadata_filter"},
        "required": False,
        "is_reference": True,
        "id": DECISION_ID,
        "path": f"10_Workspaces/Example/Decisions/{title}.md",
        "reference_reason": "budget_spent",
    }
    base.update(fields)
    return base


def payload(items: list[dict[str, Any]], signals: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    return {
        "depth": "startup",
        "scope": {"workspace_path": "10_Workspaces/Example/workspace.md", "conflicts": []},
        "usage": {"items": len(items), "characters": 0, "dropped_items": 0},
        "items": items,
        "signals": list(signals),
        "degraded_providers": [],
        "client": "example-client",
        "task_given": False,
        "session_id": "01a29025-0000-7000-8000-000000000000",
    }


def line_for(out: str, text: str) -> str:
    (line,) = [line for line in out.splitlines() if text in line]
    return line


class TestWhyABodyWasNotPrinted:
    def test_a_crowded_out_reference_carries_only_its_id(self) -> None:
        out = _context_summary(payload([item("A Settled Thing")]))
        assert line_for(out, "A Settled Thing").endswith(f"[reference {DECISION_ID}]")

    def test_the_header_says_once_why_they_were_not_printed(self) -> None:
        items = [item("First Ruling"), item("Second Ruling"), item("Third", reference_reason=None)]
        out = _context_summary(payload(items))
        header = line_for(out, "not printed")
        assert "2" in header
        assert "the budget was spent" in header
        assert out.index(header) < out.index("First Ruling")

    def test_too_large_stays_on_its_own_line(self) -> None:
        # The one a person has to act on is never folded into a count.
        large = item("A Long Standard", reference_reason="larger_than_budget", id=LARGE_ID)
        out = _context_summary(payload([large, item("A Settled Thing")]))
        assert "larger than the budget" in line_for(out, "A Long Standard")
        assert "larger than the budget" not in line_for(out, "not printed")

    def test_no_header_line_when_every_body_was_printed(self) -> None:
        printed = item("Carried", is_reference=False, reference_reason=None, body="text")
        assert "not printed" not in _context_summary(payload([printed]))


class TestUnlistedDecisions:
    def test_the_count_follows_the_last_listed_decision(self) -> None:
        items = [
            item("Newest Ruling"),
            item("Older Ruling"),
            item("A Plan", category="plan"),
        ]
        signals = [{"kind": "decisions.unlisted", "value": 48}]
        out = _context_summary(payload(items, signals))
        lines = out.splitlines()
        count = line_for(out, "48 more accepted")
        assert lines.index(count) == lines.index(line_for(out, "Older Ruling")) + 1
        assert "never4ga search --type decision" in count

    def test_the_count_is_not_also_printed_as_a_raw_signal(self) -> None:
        signals = [{"kind": "decisions.unlisted", "value": 48}]
        out = _context_summary(payload([item("Newest Ruling")], signals))
        assert "decisions.unlisted" not in out


TRACKER: list[dict[str, Any]] = [
    {"kind": "work.connection", "value": "example_tracker"},
    {"kind": "work.project", "value": "example"},
    {"kind": "work.writable", "value": True},
    {"kind": "work.sync_policy", "value": "read_write"},
    {"kind": "work.live", "value": True},
    {"kind": "work.as_of", "value": "2026-03-04T05:06:07.890000+00:00"},
    {"kind": "work.counted", "value": 12},
    {"kind": "work.by_status", "value": {"Closed": 9, "New": 3}},
    {
        "kind": "work.items",
        "value": [
            {
                "id": "41",
                "title": "Make the widget round",
                "status": "New",
                "priority": "Normal",
                "updated_at": "2026-03-03T10:00:00+00:00",
                "url": "https://tracker.example/work_packages/41",
            }
        ],
    },
]


class TestTheTrackerBlock:
    def test_the_tracker_is_one_line(self) -> None:
        out = _context_summary(payload([], TRACKER))
        tracker = line_for(out, "example_tracker")
        assert "example" in tracker
        assert "read_write" in tracker
        assert "live" in tracker
        assert "2026-03-04 05:06" in tracker
        assert "12 items" in tracker
        assert "Closed 9" in tracker
        assert "New 3" in tracker
        assert "work." not in out

    def test_a_ticket_is_one_short_line(self) -> None:
        out = _context_summary(payload([], TRACKER))
        ticket = line_for(out, "Make the widget round")
        assert "41" in ticket
        assert "New" in ticket
        assert "2026-03-03" in ticket
        # Fetched by its id with `never4ga work get`; the address is not repeated.
        assert "https://" not in ticket

    def test_a_cached_tracker_says_so(self) -> None:
        cached = [
            {"kind": "work.live", "value": False} if s["kind"] == "work.live" else s
            for s in TRACKER
        ]
        assert "cached" in line_for(_context_summary(payload([], cached)), "example_tracker")

    def test_a_truncated_count_is_said_to_be_a_floor(self) -> None:
        signals = [*TRACKER, {"kind": "work.truncated", "value": True}]
        tracker = line_for(_context_summary(payload([], signals)), "example_tracker")
        assert "at least" in tracker

    def test_a_read_only_tracker_says_so(self) -> None:
        read_only = [
            {"kind": "work.writable", "value": False}
            if s["kind"] == "work.writable"
            else {"kind": "work.sync_policy", "value": "read"}
            if s["kind"] == "work.sync_policy"
            else s
            for s in TRACKER
        ]
        tracker = line_for(_context_summary(payload([], read_only)), "example_tracker")
        assert "read only" in tracker

    def test_the_ticket_a_session_centred_on_is_marked(self) -> None:
        current = {
            "kind": "work.current",
            "value": {
                "id": "41",
                "title": "Make the widget round",
                "status": "New",
                "relations": ["40", "42"],
            },
        }
        out = _context_summary(payload([], [*TRACKER, current]))
        line = [line for line in out.splitlines() if "current" in line and "41" in line]
        assert line
        assert "40, 42" in line[0]

    def test_other_signals_are_untouched(self) -> None:
        signals = [*TRACKER, {"kind": "inbox.pending", "value": 2}]
        assert "  signal     inbox.pending = 2" in _context_summary(payload([], signals))
