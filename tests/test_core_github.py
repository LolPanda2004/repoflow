"""Unit tests for core/github.py: token discovery, client headers, response checks.

All tests are offline. `token` is lru_cached, so every test clears it before and after
via the autouse fixture to avoid cross-test contamination.
"""

from __future__ import annotations

import base64
import subprocess
from types import SimpleNamespace

import httpx
import pytest

from repoflow.core import github as gh
from repoflow.core.workspace import RepoFlowError


@pytest.fixture(autouse=True)
def _clear_token_cache():
    gh.token.cache_clear()
    yield
    gh.token.cache_clear()


def _no_gh(monkeypatch):
    monkeypatch.setattr(gh.shutil, "which", lambda name: None)


def _fake_gh(monkeypatch, *, stdout="from-gh\n", returncode=0, raise_exc=None):
    monkeypatch.setattr(gh.shutil, "which", lambda name: "/usr/bin/gh" if name == "gh" else None)

    def fake_run(*args, **kwargs):
        if raise_exc is not None:
            raise raise_exc
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="")

    monkeypatch.setattr(gh.subprocess, "run", fake_run)


def _resp(status: int, *, body: bytes | None = None, payload=None) -> httpx.Response:
    request = httpx.Request("GET", f"{gh.API}/repos/x")
    if body is not None:
        return httpx.Response(status, content=body, request=request)
    if payload is not None:
        return httpx.Response(status, json=payload, request=request)
    return httpx.Response(status, content=b"", request=request)


# --- token(): discovery order, caching, and fallback ------------------------


def test_token_prefers_GITHUB_TOKEN(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", " env-primary ")
    monkeypatch.setenv("GH_TOKEN", "env-secondary")
    assert gh.token() == "env-primary"


def test_token_falls_back_to_GH_TOKEN(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GH_TOKEN", " env-secondary ")
    _no_gh(monkeypatch)
    assert gh.token() == "env-secondary"


def test_token_strips_whitespace(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "  spaced-token\n")
    assert gh.token() == "spaced-token"


def test_token_uses_gh_cli_when_env_missing(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    _fake_gh(monkeypatch, stdout=" cli-token \n")
    assert gh.token() == "cli-token"


def test_token_returns_none_when_gh_fails(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    _fake_gh(monkeypatch, returncode=1, stdout="")
    assert gh.token() is None


def test_token_returns_none_when_gh_times_out(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    _fake_gh(monkeypatch, raise_exc=subprocess.TimeoutExpired("gh", 15))
    assert gh.token() is None


def test_token_returns_none_without_any_source(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    _no_gh(monkeypatch)
    assert gh.token() is None


def test_token_is_cached_for_process_lifetime(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "first")
    assert gh.token() == "first"
    monkeypatch.setenv("GITHUB_TOKEN", "second")
    assert gh.token() == "first"  # cached value wins


def test_token_cache_clear_picks_up_new_env(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "first")
    assert gh.token() == "first"
    monkeypatch.setenv("GITHUB_TOKEN", "second")
    gh.token.cache_clear()
    assert gh.token() == "second"


# --- require_token() --------------------------------------------------------


def test_require_token_returns_token(monkeypatch):
    monkeypatch.setattr(gh, "token", lambda: "tok")
    assert gh.require_token() == "tok"


def test_require_token_raises_when_missing(monkeypatch):
    monkeypatch.setattr(gh, "token", lambda: None)
    with pytest.raises(RepoFlowError, match="gh auth login"):
        gh.require_token()


# --- client(): headers and base_url ----------------------------------------


def test_client_without_token_has_no_auth_header(monkeypatch):
    monkeypatch.setattr(gh, "token", lambda: None)
    with gh.client() as c:
        assert "Authorization" not in c.headers
        assert str(c.base_url) == gh.API
        assert c.timeout.connect == 30


def test_client_with_token_sets_bearer(monkeypatch):
    monkeypatch.setattr(gh, "token", lambda: "tok")
    with gh.client() as c:
        assert c.headers["Authorization"] == "Bearer tok"
        assert c.headers["X-GitHub-Api-Version"] == "2022-11-28"
        assert c.headers["User-Agent"] == "repoflow-mcp"


def test_client_request_uses_offline_transport(monkeypatch):
    monkeypatch.setattr(gh, "token", lambda: None)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["accept"] = request.headers["Accept"]
        return httpx.Response(200, json={"ok": True})

    real_client = httpx.Client

    def offline_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(gh.httpx, "Client", offline_client)
    with gh.client() as c:
        resp = c.get("/repos/x")
    assert gh.check(resp) == {"ok": True}
    assert seen["url"] == gh.API + "/repos/x"
    assert seen["accept"] == "application/vnd.github+json"


# --- check(): success, errors, redaction -----------------------------------


def test_check_returns_json_for_success():
    assert gh.check(_resp(200, payload={"a": 1})) == {"a": 1}


def test_check_returns_empty_dict_for_no_content():
    assert gh.check(_resp(204)) == {}


def test_check_raises_with_status_and_body():
    with pytest.raises(RepoFlowError, match="GitHub API 404") as exc:
        gh.check(_resp(404, body=b"not found"))
    assert "not found" in str(exc.value)


def test_check_detects_rate_limit(monkeypatch):
    monkeypatch.setattr(gh, "token", lambda: None)
    with pytest.raises(RepoFlowError, match="rate limit"):
        gh.check(_resp(403, body=b"API rate limit exceeded"))


def test_check_never_echoes_token(monkeypatch):
    monkeypatch.setattr(gh, "token", lambda: "super-secret")
    with pytest.raises(RepoFlowError) as exc:
        gh.check(_resp(401, body=b"bad credentials super-secret"))
    assert "super-secret" not in str(exc.value)
    assert "***" in str(exc.value)


# --- git_auth_env(): https basic auth without touching .git/config ---------


def test_git_auth_env_encodes_token(monkeypatch):
    monkeypatch.setattr(gh, "token", lambda: "tok")
    env = gh.git_auth_env()
    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
    raw = base64.b64decode(env["GIT_CONFIG_VALUE_0"].split("basic ", 1)[1]).decode()
    assert raw == "x-access-token:tok"


def test_git_auth_env_requires_token(monkeypatch):
    monkeypatch.setattr(gh, "token", lambda: None)
    with pytest.raises(RepoFlowError, match="gh auth login"):
        gh.git_auth_env()
