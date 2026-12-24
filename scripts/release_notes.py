"""Write release notes with one line for every change since the previous release."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TYPE = re.compile(r"^(?:feat|fix|docs|chore)(?:\([\w-]+\))?!?: ")
REQUEST_NUMBER = re.compile(r" \(#\d+\)$")
SKIP_CHANGELOG = "skip-changelog"
QUERY = """
query($owner: String!, $name: String!, $tag: String!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    object(expression: $tag) {
      ... on Tag { target { ...changes } }
      ...changes
    }
  }
}
fragment changes on Commit {
  history(first: 100, after: $endCursor) {
    pageInfo { hasNextPage endCursor }
    nodes {
      oid
      message
      author { user { login } }
      associatedPullRequests(first: 1) {
        nodes { number author { login } labels(first: 20) { nodes { name } } }
      }
    }
  }
}
"""


@dataclass(frozen=True, slots=True)
class Change:
    commit: str
    subject: str
    author: str
    request: int | None = None
    labels: frozenset[str] = frozenset()


def parse(node: dict[str, Any]) -> Change:
    """Read one commit. The author of its pull request comes first, because bots have no commit account."""
    request = next(iter(node["associatedPullRequests"]["nodes"]), None)
    account = (request or {}).get("author") or node["author"]["user"] or {}
    return Change(
        commit=node["oid"],
        subject=node["message"].partition("\n")[0],
        author=account.get("login", ""),
        request=request["number"] if request else None,
        labels=frozenset(label["name"] for label in request["labels"]["nodes"]) if request else frozenset(),
    )


def line(change: Change) -> str:
    text = REQUEST_NUMBER.sub("", TYPE.sub("", change.subject))
    author = f" by @{change.author}" if change.author else ""
    source = f"#{change.request}" if change.request else change.commit
    return f"* {text[:1].upper()}{text[1:]}{author} in {source}"


def notes(changes: list[Change], repository: str, tag: str, previous: str | None) -> str:
    lines = [line(change) for change in changes if SKIP_CHANGELOG not in change.labels]
    link = f"compare/{previous}...{tag}" if previous else f"commits/{tag}"
    footer = f"**Full Changelog**: https://github.com/{repository}/{link}"
    return "\n".join(["## What's Changed", "", *lines, "", footer, ""])


def _run(*command: str) -> str:
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout


def previous_tag(tag: str) -> str | None:
    """Return the closest older version tag, or None for the first release."""
    tags = _run("git", "tag", "--merged", f"{tag}^{{commit}}", "--list", "v*", "--sort=-version:refname").split()
    return next((name for name in tags if name != tag), None)


def load(repository: str, tag: str, previous: str | None) -> list[Change]:
    """Return the commits of a release from the oldest one, without merges."""
    owner, name = repository.split("/")
    fields = ("-f", f"query={QUERY}", "-f", f"owner={owner}", "-f", f"name={name}", "-f", f"tag={tag}")
    path = ".data.repository.object | (.target // .) | .history.nodes[]"
    found = _run("gh", "api", "graphql", "--paginate", *fields, "--jq", path)
    changes = {change.commit: change for change in map(parse, map(json.loads, found.splitlines()))}
    commits = f"{previous}..{tag}" if previous else tag
    return [
        changes[commit]
        for commit in _run("git", "rev-list", "--reverse", "--topo-order", "--no-merges", commits).split()
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="for example v1.2.3")
    parser.add_argument("--out", type=Path, required=True, help="Markdown file for the notes")
    arguments = parser.parse_args()
    repository = os.environ["GITHUB_REPOSITORY"]
    previous = previous_tag(arguments.tag)
    changes = load(repository, arguments.tag, previous)
    arguments.out.write_text(notes(changes, repository, arguments.tag, previous), encoding="utf-8")


if __name__ == "__main__":
    main()
