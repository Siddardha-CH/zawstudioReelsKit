import unittest
from typing import Any

from support import load_script

release_notes = load_script("release_notes")

REPOSITORY = "zawstudiodev/zawstudioReelsKit"


def commit(message: str, user: str | None = "ada", request: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "oid": "a1b2c3",
        "message": message,
        "author": {"user": {"login": user} if user else None},
        "associatedPullRequests": {"nodes": [request] if request else []},
    }


def pull_request(number: int, author: str | None = "ada", *labels: str) -> dict[str, Any]:
    account = {"login": author} if author else None
    return {"number": number, "author": account, "labels": {"nodes": [{"name": label} for label in labels]}}


class ReleaseNotesTests(unittest.TestCase):
    def line(self, *arguments: Any) -> str:
        return str(release_notes.line(release_notes.parse(commit(*arguments))))

    def notes(self, *nodes: dict[str, Any], previous: str | None = None) -> str:
        changes = [release_notes.parse(node) for node in nodes]
        return str(release_notes.notes(changes, REPOSITORY, "v1.2.0", previous))

    def test_line_names_the_change_its_author_and_pull_request(self) -> None:
        self.assertEqual(self.line("feat: add covers", "ada", pull_request(7)), "* Add covers by @ada in #7")

    def test_squashed_pull_request_has_its_number_once_and_its_whole_title(self) -> None:
        title = "Explain a missing file, a missing sound track and silence in every loudness report"
        message = f"{title} (#7)\n\nCo-authored-by: Bea"
        self.assertEqual(self.line(message, "ada", pull_request(7)), f"* {title} by @ada in #7")

    def test_commit_without_a_pull_request_is_linked_itself(self) -> None:
        self.assertEqual(self.line("fix: keep the margin"), "* Keep the margin by @ada in a1b2c3")

    def test_author_of_the_pull_request_stands_in_for_a_bot_commit(self) -> None:
        self.assertEqual(
            self.line("Bump ruff", None, pull_request(8, "dependabot")), "* Bump ruff by @dependabot in #8"
        )

    def test_deleted_account_is_left_out(self) -> None:
        self.assertEqual(self.line("docs: explain covers", None, pull_request(9, None)), "* Explain covers in #9")

    def test_only_a_known_type_is_cut_from_the_subject(self) -> None:
        self.assertIn("* Note: keep this", self.line("note: keep this"))

    def test_skipped_pull_requests_are_left_out(self) -> None:
        text = self.notes(commit("chore: tidy", "ada", pull_request(3, "ada", "skip-changelog")), commit("feat: cut"))
        self.assertNotIn("Tidy", text)
        self.assertIn("Cut", text)

    def test_footer_compares_with_the_previous_release_when_there_is_one(self) -> None:
        self.assertIn(f"{REPOSITORY}/commits/v1.2.0", self.notes())
        self.assertIn(f"{REPOSITORY}/compare/v1.1.0...v1.2.0", self.notes(previous="v1.1.0"))


if __name__ == "__main__":
    unittest.main()
