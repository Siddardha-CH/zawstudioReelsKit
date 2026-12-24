import unittest
from typing import Any

from support import ROOT, load_script

review_pr = load_script("review_pr")

BODY = """## Type of change

- [x] New feature
- [ ] Bug fix

## What changed

A new check.

## Verification

With unit tests.

- [x] Documentation is up to date

## Risk and security impact

None, it only reads files.
"""


def request(**changes: Any) -> Any:
    data: dict[str, Any] = {
        "title": "Add a margin check for captions",
        "body": BODY,
        "labels": frozenset(),
        "from_bot": False,
        "commits": ("feat: add a margin check",),
        "authors": ("someone", "Someone <1+someone@users.noreply.github.com>"),
        "files": {"src/reelskit/ci.py": 100, "changelog/margin-check.added.md": 100},
    }
    return review_pr.PullRequest(**(data | changes))


def failed(**changes: Any) -> list[str]:
    return [rule for rule, problems in review_pr.review(request(**changes)).items() if problems]


class ReviewTests(unittest.TestCase):
    def test_good_pull_request_passes(self) -> None:
        self.assertEqual(failed(), [])

    def test_titles(self) -> None:
        for title in ("fix: repair the margins", "add a margin check", "Fix", "Add a margin check.", "A" * 101):
            with self.subTest(title=title):
                self.assertEqual(failed(title=title), ["Title"])

    def test_untouched_template_fails(self) -> None:
        template = (ROOT / ".github/PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")
        self.assertEqual(len(review_pr.body_problems(template)), 1 + len(review_pr.TEXT_SECTIONS))

    def test_section_with_only_a_comment_is_empty(self) -> None:
        self.assertEqual(failed(body=BODY.replace("A new check.", "<!-- explain -->")), ["Description"])

    def test_every_section_is_needed(self) -> None:
        for name in (review_pr.TYPE_SECTION, *review_pr.TEXT_SECTIONS):
            with self.subTest(name=name):
                problems = review_pr.body_problems(BODY.replace(f"## {name}", "## Other"))
                self.assertEqual(len(problems), 1)
                self.assertIn(name, problems[0])

    def test_type_must_be_ticked(self) -> None:
        self.assertEqual(failed(body=BODY.replace("[x] New", "[ ] New")), ["Description"])

    def test_ticked_boxes_do_not_replace_a_text(self) -> None:
        self.assertEqual(failed(body=BODY.replace("With unit tests.", "")), ["Description"])

    def test_windows_line_endings_are_accepted(self) -> None:
        self.assertEqual(failed(body=BODY.replace("\n", "\r\n")), [])

    def test_commit_types(self) -> None:
        for subject in ("add a check", "feature: add a check", "fix:add a check"):
            with self.subTest(subject=subject):
                self.assertEqual(failed(commits=(subject,)), ["Commits"])

    def test_forbidden_files(self) -> None:
        for name in ("work/a.txt", ".env", "config/.env.local", "cookies.txt", "server.pem", "docs/film.MP4"):
            with self.subTest(name=name):
                self.assertEqual(failed(files={name: 10}), ["Files"])
        self.assertEqual(failed(files={"docs/large.svg": review_pr.MAX_FILE_BYTES + 1}), ["Files"])

    def test_change_file_is_needed_for_code(self) -> None:
        code = {"src/reelskit/ci.py": 10}
        self.assertEqual(failed(files=code), ["Changelog"])
        self.assertEqual(failed(files=code, labels=frozenset({"skip-changelog"})), [])
        self.assertEqual(failed(files={"README.md": 10}), [])
        self.assertEqual(failed(files={**code, "changelog/README.md": 10}), ["Changelog"])

    def test_change_file_must_name_its_type(self) -> None:
        for name in ("changelog/margins.md", "changelog/margins.feature.md", "changelog/margins.fixed.txt"):
            with self.subTest(name=name):
                self.assertEqual(failed(files={name: 10}), ["Changelog"])
                self.assertEqual(failed(files={name: 10}, labels=frozenset({"skip-changelog"})), ["Changelog"])

    def test_only_a_release_changes_the_changelog(self) -> None:
        files = {"src/reelskit/ci.py": 10, "CHANGELOG.md": 10, "changelog/margins.fixed.md": 10}
        self.assertEqual(failed(files=files), ["Changelog"])
        self.assertEqual(failed(files={"CHANGELOG.md": 10}, labels=frozenset({"skip-changelog"})), [])
        release = {"src/reelskit/__init__.py": 10, "pyproject.toml": 10, "CHANGELOG.md": 10}
        self.assertEqual(failed(files=release), ["Changelog"])
        self.assertEqual(failed(files=release, removed=frozenset({"changelog/margins.fixed.md"})), [])

    def test_waiting_entries_are_not_lost(self) -> None:
        removed = frozenset({"changelog/margins.fixed.md"})
        for files in ({"README.md": 10}, {"src/reelskit/ci.py": 10}):
            with self.subTest(files=files):
                self.assertEqual(failed(files=files, removed=removed), ["Changelog"])
                self.assertEqual(failed(files=files, removed=removed, labels=frozenset({"skip-changelog"})), [])

    def test_bots_are_not_credited(self) -> None:
        trailer = "Helper <1+helper-app[bot]@users.noreply.github.com>"
        for authors in (("helper-app[bot]",), ("someone", trailer)):
            with self.subTest(authors=authors):
                self.assertEqual(failed(authors=authors), ["Authors"])
                self.assertEqual(failed(authors=authors, from_bot=True), ["Authors"])
        self.assertEqual(failed(authors=("dependabot[bot]",), from_bot=True), [])

    def test_bots_only_follow_the_file_rule(self) -> None:
        self.assertEqual(failed(from_bot=True, title="bump", body="", commits=("Bump x",)), [])
        self.assertEqual(failed(from_bot=True, files={"a.mp4": 1}), ["Files"])

    def test_report_escapes_table_cells(self) -> None:
        text = review_pr.report({"Title": ["a | b"], "Files": []})
        self.assertIn("| Title | a \\| b |", text)
        self.assertIn("1 of 2 rules", text)


if __name__ == "__main__":
    unittest.main()
