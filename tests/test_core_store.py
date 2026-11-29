"""Unit tests for repoflow.core.store.FindingStore.

No network and no real home directory: every test points REPOFLOW_WORKSPACE at a
fresh tmp_path, so the on-disk layout can be asserted directly.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from repoflow.core.models import Finding, Location
from repoflow.core.store import FindingStore
from repoflow.core.workspace import RepoFlowError

REPO = "demo/proj"


@pytest.fixture
def ws(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "ws"
    monkeypatch.setenv("REPOFLOW_WORKSPACE", str(root))
    return root


def finding(title: str = "Issue", **kw) -> Finding:
    defaults = {"id": "", "repo": "", "title": title, "source": "test"}
    defaults.update(kw)
    return Finding(**defaults)


def test_store_creates_expected_layout(ws):
    store = FindingStore(REPO)
    expected = ws / ".repoflow" / "demo__proj"
    assert store.dir == expected
    assert expected.is_dir()
    assert store.path == expected / "findings.json"
    assert not store.path.exists()  # created lazily on first write


def test_add_assigns_sequential_ids_and_stamps_repo(ws):
    store = FindingStore(REPO)
    a = store.add(finding("first"))
    b = store.add(finding("second"))
    assert (a.id, b.id) == ("F-001", "F-002")
    assert a.repo == b.repo == REPO
    assert [f.title for f in store.all()] == ["first", "second"]


def test_add_persists_json_to_disk(ws):
    store = FindingStore(REPO)
    store.add(finding("with location", location=Location(file="src/a.py", line=7)))
    raw = json.loads(store.path.read_text(encoding="utf-8"))
    assert len(raw) == 1
    assert raw[0]["title"] == "with location"
    assert raw[0]["location"] == {"file": "src/a.py", "line": 7, "end_line": None, "function": None}


def test_all_returns_empty_for_fresh_store(ws):
    assert FindingStore(REPO).all() == []


def test_read_back_round_trips_nested_models(ws):
    store = FindingStore(REPO)
    store.add(finding("nested", location=Location(file="m.py", line=1, function="f")))
    got = store.all()[0]
    assert isinstance(got.location, Location)
    assert got.location.function == "f"
    assert got.source == "test" and got.status == "candidate"


def test_get_by_id(ws):
    store = FindingStore(REPO)
    first = store.add(finding("first"))
    store.add(finding("second"))
    got = store.get(first.id)
    assert got.title == "first"


def test_get_missing_id_raises_with_helpful_message(ws):
    store = FindingStore(REPO)
    with pytest.raises(RepoFlowError, match="No finding F-999") as exc:
        store.get("F-999")
    assert "list_findings" in str(exc.value)


def test_update_existing(ws):
    store = FindingStore(REPO)
    item = store.add(finding("before"))
    item.title = "after"
    item.status = "confirmed"
    store.update(item)
    got = store.get("F-001")
    assert got.title == "after" and got.status == "confirmed"
    assert len(store.all()) == 1  # update does not append


def test_update_missing_id_raises(ws):
    store = FindingStore(REPO)
    with pytest.raises(RepoFlowError, match="No finding F-404"):
        store.update(finding("ghost", id="F-404"))


def test_bad_input_is_not_silently_accepted(ws):
    store = FindingStore(REPO)
    with pytest.raises((TypeError, AttributeError)):
        store.add("not a Finding")  # type: ignore[arg-type]
    assert store.all() == []


def test_instances_are_isolated_by_repo(ws):
    a = FindingStore("demo/one")
    b = FindingStore("demo/two")
    a.add(finding("only in one"))
    assert b.all() == []
    assert a.dir != b.dir


def test_artifact_path_stays_inside_store_dir(ws):
    store = FindingStore(REPO)
    p = store.artifact_path("repo-map.json")
    assert p == store.dir / "repo-map.json"
    assert p.parent == store.dir
