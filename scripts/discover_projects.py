#!/usr/bin/env python3
"""Automated public repository discovery engine for Someone001's GitHub profile README.

Zero third-party dependencies (Python stdlib only).
Updates ONLY the block between <!-- AUTO-PROJECTS:START --> and <!-- AUTO-PROJECTS:END -->.
Respects manual_lock entries in projects.json so curated flagship dossiers are never touched.
"""

from __future__ import annotations

import argparse
import base64
import html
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


def fetch_public_repos(username: str, token: str | None, getter=api_get) -> list[dict]:
    repos: list[dict] = []
    seen_names: set[str] = set()
    page = 1
    while page <= 10:
        url = f"{API_BASE}/users/{username}/repos?type=public&sort=pushed&direction=desc&per_page=100&page={page}"
        batch, headers = getter(url, token)
        if not isinstance(batch, list) or not batch:
            break
        for r in batch:
            name_low = (r.get("name") or "").lower()
            if r.get("private", False) or not name_low or name_low in seen_names:
                continue
            seen_names.add(name_low)
            repos.append(r)
        link = headers.get("link", "")
        if 'rel="next"' not in link:
            break
        page += 1
    return repos


def extract_readme_summary(owner: str, repo_name: str, token: str | None, getter=api_get) -> str:
    url = f"{API_BASE}/repos/{owner}/{repo_name}/readme"
    try:
        data, _ = getter(url, token)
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


def escape_md(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    cleaned = html.escape(cleaned, quote=False)
    return cleaned.replace("|", "\\|")


def load_manual_locks(catalog_path: pathlib.Path | None) -> set[str]:
    if not catalog_path or not catalog_path.exists():
        return set()
    try:
        data = json.loads(catalog_path.read_text(encoding="utf-8"))
    except Exception:
        return set()
    return {
        p["name"].lower()
        for p in data.get("projects", [])
        if p.get("manual_lock") or p.get("featured")
    }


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


def filter_and_rank(
    all_repos: list[dict],
    config: dict,
    manual_locks: set[str] | None = None,
    readme_fn=None,
    log_fn=None,
) -> list[dict]:
    def log(msg: str) -> None:
        if log_fn:
            log_fn(msg)

    username = config["username"]
    featured = {n.lower() for n in config.get("featured_exclude", [])} | (manual_locks or set())
    excluded = {n.lower() for n in config.get("exclude_repos", [])}
    pinned = [n.lower() for n in config.get("pinned", [])]
    include_forks = bool(config.get("include_forks", False))
    include_archived = bool(config.get("include_archived", False))
    min_size_kb = int(config.get("min_size_kb", 5))
    require_desc = bool(config.get("require_description_or_readme", True))
    max_items = int(config.get("max_auto_projects", 6))

    seen: set[str] = set()
    candidates: list[dict] = []

    for repo in all_repos:
        name = (repo.get("name") or "").strip()
        low = name.lower()
        if not name or low in seen:
            log(f"[skip:duplicate] {name}")
            continue
        seen.add(low)

        if repo.get("private", False):
            log(f"[exclude:private] {name}")
            continue
        if low in featured:
            log(f"[exclude:manual_lock] {name}")
            continue
        if low in excluded:
            log(f"[exclude:config] {name}")
            continue
        if not include_forks and repo.get("fork", False):
            log(f"[exclude:fork] {name}")
            continue
        if not include_archived and repo.get("archived", False):
            log(f"[exclude:archived] {name}")
            continue
        if int(repo.get("size", 0)) < min_size_kb:
            log(f"[exclude:min_size_kb] {name} ({repo.get('size', 0)} KB < {min_size_kb} KB)")
            continue

        desc = (repo.get("description") or "").strip()
        if not desc and readme_fn:
            desc = readme_fn(username, name)
        if require_desc and not desc:
            log(f"[exclude:no_description] {name}")
            continue

        entry = {
            "name": name,
            "url": repo["html_url"],
            "description": truncate(desc or "Public repository.", 130),
            "language": repo.get("language") or "—",
            "category": classify_repo(repo, config),
            "pushed_at": repo.get("pushed_at") or "",
            "pin_rank": pinned.index(low) if low in pinned else 999,
        }
        log(f"[include:{entry['category']}] {name}")
        candidates.append(entry)

    pinned_items = sorted([c for c in candidates if c["pin_rank"] < 999], key=lambda r: r["pin_rank"])
    other_items = sorted([c for c in candidates if c["pin_rank"] == 999], key=lambda r: (r["pushed_at"], r["name"].lower()), reverse=True)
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
            name = escape_md(r["name"])
            cat = escape_md(r["category"])
            lang = escape_md(r["language"])
            desc = escape_md(r["description"])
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


def replace_section(content: str, block: str) -> str:
    if content.count(START_MARKER) != 1 or content.count(END_MARKER) != 1:
        raise ValueError("README.md must contain exactly one AUTO-PROJECTS START and END marker.")
    pattern = re.compile(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER),
        flags=re.DOTALL,
    )
    return pattern.sub(block, content, count=1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Update AUTO-PROJECTS section in README.md")
    parser.add_argument("--config", default="config/projects.json")
    parser.add_argument("--catalog", default="projects.json")
    parser.add_argument("--readme", default="README.md")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    config = json.loads(pathlib.Path(args.config).read_text(encoding="utf-8"))
    manual_locks = load_manual_locks(pathlib.Path(args.catalog))
    token = os.environ.get("GITHUB_TOKEN")

    all_repos = fetch_public_repos(config["username"], token)
    repos = filter_and_rank(
        all_repos,
        config,
        manual_locks=manual_locks,
        readme_fn=lambda owner, name: extract_readme_summary(owner, name, token),
        log_fn=(lambda m: print(m, file=sys.stderr)) if args.verbose else None,
    )
    block = render_section(repos)
    validate_markdown(block)

    if args.dry_run:
        print(block)
        print(f"\n[dry-run] Discovered {len(repos)} eligible repositories.", file=sys.stderr)
        return 0

    readme_path = pathlib.Path(args.readme)
    content = readme_path.read_text(encoding="utf-8")
    updated = replace_section(content, block)
    if updated == content:
        print("[ok] No changes to AUTO-PROJECTS section.")
        return 0

    readme_path.write_text(updated, encoding="utf-8")
    print(f"[ok] Updated AUTO-PROJECTS section with {len(repos)} repositories.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
