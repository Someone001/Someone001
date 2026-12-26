#!/usr/bin/env python3
"""Automated public repository discovery for Someone001's GitHub profile README.

Zero third-party dependencies (Python stdlib only).
Updates ONLY the block between <!-- AUTO-PROJECTS:START --> and <!-- AUTO-PROJECTS:END -->.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request

START_MARKER = "<!-- AUTO-PROJECTS:START -->"
END_MARKER = "<!-- AUTO-PROJECTS:END -->"
API_BASE = "https://api.github.com"


def api_get(url: str, token: str | None) -> tuple[object, dict[str, str]]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Someone001-Project-Discovery",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            remaining = resp.headers.get("X-RateLimit-Remaining")
            if remaining is not None and remaining.isdigit() and int(remaining) < 5:
                print(f"[warn] Low GitHub API rate limit remaining: {remaining}", file=sys.stderr)
            data = json.loads(resp.read().decode("utf-8"))
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return data, resp_headers
    except urllib.error.HTTPError as err:
        raise RuntimeError(f"GitHub API HTTP {err.code} for {url}") from err


def fetch_public_repos(username: str, token: str | None) -> list[dict]:
    repos: list[dict] = []
    page = 1
    while page <= 10:
        url = f"{API_BASE}/users/{username}/repos?type=public&sort=pushed&direction=desc&per_page=100&page={page}"
        batch, headers = api_get(url, token)
        if not isinstance(batch, list) or not batch:
            break
        repos.extend(r for r in batch if not r.get("private", False))
        link = headers.get("link", "")
        if 'rel="next"' not in link:
            break
        page += 1
    return repos


def extract_readme_summary(owner: str, repo_name: str, token: str | None) -> str:
    url = f"{API_BASE}/repos/{owner}/{repo_name}/readme"
    try:
        data, _ = api_get(url, token)
    except RuntimeError:
        return ""
    if not isinstance(data, dict) or "content" not in data:
        return ""
    try:
        raw = base64.b64decode(data["content"]).decode("utf-8", errors="ignore")
    except Exception:
        return ""

    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith(("#", "![", "[![", "<", "---", "```", "|", "*")):
            continue
        # Strip blockquote prefix and inline markdown
        s = re.sub(r"^>\s*", "", s)
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
        s = re.sub(r"[*_`]", "", s).strip()
        if len(s) >= 20:
            return truncate(s, 130)
    return ""


def truncate(text: str, limit: int = 130) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(".,;:-")
    return f"{cut}…"


def sanitize_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def classify_repo(repo: dict, config: dict) -> str:
    topics = [t.lower() for t in (repo.get("topics") or [])]
    name = (repo.get("name") or "").lower()
    lang = (repo.get("language") or "").lower()
    haystack = set(topics) | {lang}
    hay_text = f"{name} {(repo.get('description') or '').lower()}"

    for label, keywords in config.get("category_rules", {}).items():
        for kw in keywords:
            k = kw.lower()
            if k in haystack or k in hay_text:
                return label
    return config.get("default_category", "SOFTWARE")


def discover(config: dict, token: str | None) -> list[dict]:
    username = config["username"]
    featured = {n.lower() for n in config.get("featured_exclude", [])}
    excluded = {n.lower() for n in config.get("exclude_repos", [])}
    pinned = [n.lower() for n in config.get("pinned", [])]
    include_forks = bool(config.get("include_forks", False))
    include_archived = bool(config.get("include_archived", False))
    min_size_kb = int(config.get("min_size_kb", 5))
    require_desc = bool(config.get("require_description_or_readme", True))
    max_items = int(config.get("max_auto_projects", 6))

    all_repos = fetch_public_repos(username, token)
    candidates: list[dict] = []

    for repo in all_repos:
        name = repo.get("name", "")
        low = name.lower()
        if repo.get("private", False):
            continue
        if low in featured or low in excluded:
            continue
        if not include_forks and repo.get("fork", False):
            continue
        if not include_archived and repo.get("archived", False):
            continue
        if int(repo.get("size", 0)) < min_size_kb:
            continue

        desc = (repo.get("description") or "").strip()
        if not desc:
            desc = extract_readme_summary(username, name, token)
        if require_desc and not desc:
            continue

        candidates.append({
            "name": name,
            "url": repo["html_url"],
            "description": truncate(desc or "Public repository.", 130),
            "language": repo.get("language") or "—",
            "category": classify_repo(repo, config),
            "pushed_at": repo.get("pushed_at") or "",
            "pin_rank": pinned.index(low) if low in pinned else 999,
        })

    candidates.sort(key=lambda r: (r["pin_rank"], r["pushed_at"]), reverse=False)
    # Within same pin_rank, sort newest pushed first
    pinned_items = sorted([c for c in candidates if c["pin_rank"] < 999], key=lambda r: r["pin_rank"])
    other_items = sorted([c for c in candidates if c["pin_rank"] == 999], key=lambda r: r["pushed_at"], reverse=True)
    return (pinned_items + other_items)[:max_items]


def render_section(repos: list[dict]) -> str:
    if not repos:
        body = "_No additional eligible public repositories discovered._"
    else:
        lines = [
            "| Dossier | Classification | Primary Stack | Briefing |",
            "| :--- | :--- | :--- | :--- |",
        ]
        for r in repos:
            name = sanitize_cell(r["name"])
            cat = sanitize_cell(r["category"])
            lang = sanitize_cell(r["language"])
            desc = sanitize_cell(r["description"])
            url = r["url"]
            lines.append(f"| [**{name}**]({url}) | `{cat}` | `{lang}` | {desc} |")
        body = "\n".join(lines)

    return f"{START_MARKER}\n{body}\n{END_MARKER}"


def validate_markdown(block: str) -> None:
    if block.count(START_MARKER) != 1 or block.count(END_MARKER) != 1:
        raise ValueError("Generated block has invalid markers.")
    if "file:///" in block:
        raise ValueError("Forbidden local file:/// URL in generated Markdown.")
    for line in block.splitlines():
        if line.startswith("|") and line.count("|") < 5:
            raise ValueError(f"Malformed table row: {line}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Update AUTO-PROJECTS section in README.md")
    parser.add_argument("--config", default="config/projects.json")
    parser.add_argument("--readme", default="README.md")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    config_path = pathlib.Path(args.config)
    readme_path = pathlib.Path(args.readme)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    token = os.environ.get("GITHUB_TOKEN")

    repos = discover(config, token)
    block = render_section(repos)
    validate_markdown(block)

    if args.dry_run:
        print(block)
        print(f"\n[dry-run] Discovered {len(repos)} eligible repositories.", file=sys.stderr)
        return 0

    content = readme_path.read_text(encoding="utf-8")
    if content.count(START_MARKER) != 1 or content.count(END_MARKER) != 1:
        raise ValueError("README.md must contain exactly one AUTO-PROJECTS START and END marker.")

    pattern = re.compile(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER),
        flags=re.DOTALL,
    )
    updated = pattern.sub(block, content, count=1)
    if updated == content:
        print("[ok] No changes to AUTO-PROJECTS section.")
        return 0

    readme_path.write_text(updated, encoding="utf-8")
    print(f"[ok] Updated AUTO-PROJECTS section with {len(repos)} repositories.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
