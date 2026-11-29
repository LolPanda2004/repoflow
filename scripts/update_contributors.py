"""Draw the README contributors card: avatar, name and merged PRs for each contributor.

Run by .github/workflows/contributors.yml after each push to main. Standard library only.

    python scripts/update_contributors.py OWNER/REPO OUT.svg

GITHUB_TOKEN is used if set. PR titles come from users, so all text is XML-escaped.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import urllib.request
from xml.sax.saxutils import escape

API = "https://api.github.com"
COLS = 3
CARD_W, CARD_H, GAP = 300, 132, 12
MAX_TITLES = 3
TITLE_CHARS = 38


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


def _short(text: str, n: int = TITLE_CHARS) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def render_svg(contributors: list[dict], avatars: dict[str, str]) -> str:
    rows = max(1, -(-len(contributors) // COLS))
    width = COLS * CARD_W + (COLS - 1) * GAP
    height = rows * CARD_H + (rows - 1) * GAP
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">',
        "<style>.n{font-size:15px;font-weight:600;fill:#0969da}.c{font-size:12px;fill:#57606a}"
        ".t{font-size:12px;fill:#24292f}"
        "@media (prefers-color-scheme:dark){.n{fill:#58a6ff}.c{fill:#8b949e}.t{fill:#c9d1d9}"
        ".b{fill:#161b22;stroke:#30363d}}</style>",
    ]
    for i, person in enumerate(contributors):
        x = (i % COLS) * (CARD_W + GAP)
        y = (i // COLS) * (CARD_H + GAP)
        login = escape(person["login"])
        n = len(person["prs"])
        out.append(f'<g transform="translate({x},{y})">')
        out.append(
            f'<rect class="b" width="{CARD_W}" height="{CARD_H}" rx="8" fill="#f6f8fa" stroke="#d0d7de"/>'
        )
        out.append(f'<clipPath id="a{i}"><circle cx="36" cy="36" r="22"/></clipPath>')
        if person["login"] in avatars:
            out.append(
                f'<image href="data:image/png;base64,{avatars[person["login"]]}" x="14" y="14" '
                f'width="44" height="44" clip-path="url(#a{i})"/>'
            )
        out.append(f'<text class="n" x="70" y="32">@{login}</text>')
        out.append(f'<text class="c" x="70" y="50">{n} PR{"s" if n != 1 else ""} merged</text>')
        for j, pr in enumerate(person["prs"][-MAX_TITLES:][::-1]):
            line = escape(f"#{pr['number']} {_short(pr['title'])}")
            out.append(f'<text class="t" x="14" y="{80 + j * 17}">{line}</text>')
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
            data = _get(f"{person['avatar_url']}{sep}s=88")
            avatars[person["login"]] = base64.b64encode(data).decode("ascii")
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(render_svg(contributors, avatars))
    print(f"Wrote {out_path} with {len(contributors)} contributors.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
