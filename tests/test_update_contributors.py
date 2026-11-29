"""Tests for scripts/update_contributors.py (no network)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "update_contributors.py"
_spec = importlib.util.spec_from_file_location("update_contributors", SCRIPT)
uc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(uc)


def _pr(number, login, merged_at, title="t", type_="User"):
    return {
        "number": number,
        "title": title,
        "merged_at": merged_at,
        "user": {"login": login, "type": type_, "avatar_url": f"https://x/{login}"},
    }


def test_groups_by_author_and_skips_bots():
    prs = [
        _pr(1, "alice", "2026-01-01"),
        _pr(2, "dependabot[bot]", "2026-01-02", type_="Bot"),
        _pr(3, "bob", "2026-01-03"),
        _pr(4, "bob", "2026-01-04"),
    ]
    people = uc.group_contributors(prs)
    assert [p["login"] for p in people] == ["bob", "alice"]
    assert [pr["number"] for pr in people[0]["prs"]] == [3, 4]


def test_ties_keep_first_merge_order():
    people = uc.group_contributors([_pr(2, "zed", "2026-01-02"), _pr(1, "amy", "2026-01-01")])
    assert [p["login"] for p in people] == ["amy", "zed"]


def test_render_shows_only_icons():
    people = uc.group_contributors(
        [_pr(7, "eve", "2026-01-01", title="secret title"), _pr(8, "<x>", "2026-01-02")]
    )
    svg = uc.render_svg(people, {"eve": "AAAA"})
    assert "data:image/png;base64,AAAA" in svg
    assert "secret title" not in svg and "PR merged" not in svg
    assert "<text" not in svg
    assert "&lt;x&gt;" in svg and "<x>" not in svg


def test_render_empty_is_valid():
    svg = uc.render_svg([], {})
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
