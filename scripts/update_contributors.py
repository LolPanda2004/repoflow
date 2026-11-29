"""Draw the README contributors card: one round profile icon per contributor with a merged PR.

Run by .github/workflows/contributors.yml after each push to main. Standard library only.

    python scripts/update_contributors.py OWNER/REPO OUT.svg

GITHUB_TOKEN is used if set. Logins are XML-escaped.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import urllib.request
from xml.sax.saxutils import escape

API = "https://api.github.com"
COLS = 12
SIZE, GAP = 64, 12


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "repoflow-contributors"})
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith(API):
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("Accept", "application/vnd.github+json")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def fetch_merged_prs(repo: str) -> list[dict]:
    prs: list[dict] = []
    page = 1
    while True:
        batch = json.loads(_get(f"{API}/repos/{repo}/pulls?state=closed&per_page=100&page={page}"))
        prs += [p for p in batch if p.get("merged_at")]
        if len(batch) < 100:
            return prs
        page += 1


def group_contributors(prs: list[dict]) -> list[dict]:
    """One entry per human author, most merged PRs first, then earliest first merge."""
    people: dict[str, dict] = {}
    for pr in sorted(prs, key=lambda p: p["merged_at"]):
        user = pr.get("user") or {}
        login = user.get("login", "")
        if not login or user.get("type") == "Bot" or login.endswith("[bot]"):
            continue
        person = people.setdefault(
            login, {"login": login, "avatar_url": user.get("avatar_url", ""), "prs": []}
        )
        person["prs"].append({"number": pr["number"], "title": pr.get("title") or ""})
    order = list(people)
    return sorted(people.values(), key=lambda p: (-len(p["prs"]), order.index(p["login"])))


def render_svg(contributors: list[dict], avatars: dict[str, str]) -> str:
    """A grid of round avatars, no text. Order: most merged PRs first."""
    cols = max(1, min(COLS, len(contributors)))
    rows = max(1, -(-len(contributors) // COLS))
    width = cols * SIZE + (cols - 1) * GAP
    height = rows * SIZE + (rows - 1) * GAP
    r = SIZE // 2
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
    ]
    for i, person in enumerate(contributors):
        x = (i % COLS) * (SIZE + GAP)
        y = (i // COLS) * (SIZE + GAP)
        login = escape(person["login"])
        out.append(f'<g transform="translate({x},{y})"><title>@{login}</title>')
        out.append(f'<clipPath id="a{i}"><circle cx="{r}" cy="{r}" r="{r}"/></clipPath>')
        if person["login"] in avatars:
            out.append(
                f'<image href="data:image/png;base64,{avatars[person["login"]]}" '
                f'width="{SIZE}" height="{SIZE}" clip-path="url(#a{i})"/>'
            )
        else:
            out.append(f'<circle cx="{r}" cy="{r}" r="{r}" fill="#d0d7de"/>')
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    repo, out_path = argv[1], argv[2]
    contributors = group_contributors(fetch_merged_prs(repo))
    avatars = {}
    for person in contributors:
        if person["avatar_url"]:
            sep = "&" if "?" in person["avatar_url"] else "?"
            data = _get(f"{person['avatar_url']}{sep}s=128")
            avatars[person["login"]] = base64.b64encode(data).decode("ascii")
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(render_svg(contributors, avatars))
    print(f"Wrote {out_path} with {len(contributors)} contributors.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
