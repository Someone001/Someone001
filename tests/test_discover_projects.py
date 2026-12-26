import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import discover_projects as dp


BASE_CONFIG = {
    "username": "Someone001",
    "featured_exclude": ["Outsight", "Markify", "not-ur-ai-slop"],
    "exclude_repos": ["Someone001", "scratch-test"],
    "pinned": ["SIH-Argus"],
    "include_forks": False,
    "include_archived": False,
    "require_description_or_readme": True,
    "min_size_kb": 5,
    "max_auto_projects": 4,
    "default_category": "SOFTWARE",
    "category_rules": {
        "CYBERSECURITY": ["security", "soc", "sentinel"],
        "WEB": ["react", "fastapi", "javascript"],
    },
}


def make_repo(name, **overrides):
    r = {
        "name": name,
        "html_url": f"https://github.com/Someone001/{name}",
        "description": f"Valid project {name}",
        "language": "Python",
        "topics": [],
        "fork": False,
        "archived": False,
        "private": False,
        "size": 100,
        "pushed_at": "2026-12-01T00:00:00Z",
    }
    r.update(overrides)
    return r


class TestDiscoverProjects(unittest.TestCase):
    def test_excludes_forks_archived_private_and_small(self):
        repos = [
            make_repo("forked-one", fork=True),
            make_repo("archived-one", archived=True),
            make_repo("private-one", private=True),
            make_repo("empty-one", size=2),
            make_repo("valid-one"),
        ]
        out = dp.filter_and_rank(repos, BASE_CONFIG)
        self.assertEqual([r["name"] for r in out], ["valid-one"])

    def test_excludes_flagship_and_manual_locks(self):
        repos = [
            make_repo("Outsight"),
            make_repo("Markify"),
            make_repo("not-ur-ai-slop"),
            make_repo("Someone001"),
            make_repo("scratch-test"),
            make_repo("LockedRepo"),
            make_repo("SIH-Argus", topics=["soc"]),
        ]
        out = dp.filter_and_rank(repos, BASE_CONFIG, manual_locks={"lockedrepo"})
        self.assertEqual([r["name"] for r in out], ["SIH-Argus"])
        self.assertEqual(out[0]["category"], "CYBERSECURITY")

    def test_duplicate_prevention(self):
        repos = [make_repo("dup-app"), make_repo("dup-app"), make_repo("DUP-APP")]
        out = dp.filter_and_rank(repos, BASE_CONFIG)
        self.assertEqual(len(out), 1)

    def test_markdown_escaping(self):
        escaped = dp.escape_md("Pipe | <script>  newline\nhere")
        self.assertIn("\\|", escaped)
        self.assertIn("&lt;script&gt;", escaped)
        self.assertNotIn("\n", escaped)

    def test_section_replacement_preserves_surrounding(self):
        original = "HERO\n<!-- AUTO-PROJECTS:START -->\nold\n<!-- AUTO-PROJECTS:END -->\nFOOTER"
        block = dp.render_section([])
        updated = dp.replace_section(original, block)
        self.assertTrue(updated.startswith("HERO\n"))
        self.assertTrue(updated.endswith("\nFOOTER"))
        self.assertIn("No additional eligible public repositories discovered.", updated)

    def test_pagination_handles_next_link(self):
        calls = []

        def fake_getter(url, token):
            calls.append(url)
            if url.endswith("&page=1"):
                return [make_repo("repo-a")], {"link": '<https://api.github.com/next>; rel="next"'}
            return [make_repo("repo-b")], {}

        res = dp.fetch_public_repos("Someone001", None, getter=fake_getter)
        self.assertEqual(len(calls), 2)
        self.assertEqual([r["name"] for r in res], ["repo-a", "repo-b"])


if __name__ == "__main__":
    unittest.main()
