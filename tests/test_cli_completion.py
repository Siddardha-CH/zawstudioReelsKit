import argparse
import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path

from reelskit.cli.app import build_parser, main
from reelskit.cli.completion import SHELLS, build_script
from support import ROOT

PROJECTS = {"work/projects/summer-sale", "work/projects/two words", "work/projects/a[1]"}
ODD_WORDS = ["it's", "$HOME", "back\\slash", "[x]"]
CASES: dict[tuple[str, ...], set[str]] = {
    ("ren",): {"render"},
    ("render", "--q"): {"--quality"},
    ("render", "work/projects/summer-sale", "--quality", ""): {"draft", "standard", "master"},
    ("render", ""): PROJECTS,
    ("render", "tw"): {"work/projects/two words"},
    ("render", "work/projects/s"): {"work/projects/summer-sale"},
    ("render", "a["): {"work/projects/a[1]"},
    ("render", "work/projects/a[1"): {"work/projects/a[1]"},
    ("render", "--workers", "2", "--skip-loudness", ""): PROJECTS,
    ("check", "--deep", ""): PROJECTS,
    ("frames", "--at", "1", "2.5", "--out", "a.png", ""): PROJECTS,
    ("frames", "--at", "1", "2.5", "--o"): {"--out"},
    ("theme", ""): {"import"},
    ("version", ""): {"-h", "--help", "--json"},
    ("odd", ""): set(ODD_WORDS),
    ("odd", "b"): {"back\\slash"},
    ("odd", "["): {"[x]"},
}
BASH = """
answer() {
    COMP_WORDS=("$@")
    COMP_CWORD=$(($# - 1))
    _reels reels "${!#}"
    printf '%s\\n' "${COMPREPLY[@]}" ---
}
compopt() { return 0; }
source ./script
PATH=
"""
ZSH = """
offer() { local word; for word; do [[ $word == $PREFIX* || ${word:t} == $PREFIX* ]] && print -r -- $word; done; }
compdef() { return 0; }
compset() { return 1; }
_files() { return 0; }
compadd() { offer work/projects/${^projects}; }
_describe() { offer "${(@)${(@P)2}%%:*}"; }
answer() { words=("$@"); CURRENT=$#; PREFIX=${@[-1]}; _reels; print -r -- ---; }
source ./script
PATH=
"""
FISH = """
function answer
    complete -C "$argv"
    echo ---
end
source ./script
set PATH
"""
POWERSHELL = """
function Get-Answer([string]$line) {
    (TabExpansion2 -inputScript $line -cursorColumn $line.Length).CompletionMatches | ForEach-Object CompletionText
    '---'
}
. ./script.ps1
$env:PATH = ''
"""


def _commands(parser: argparse.ArgumentParser, place: str) -> Iterator[tuple[str, argparse.ArgumentParser]]:
    yield place, parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, command in action.choices.items():
                yield from _commands(command, f"{place} {name}")


def _parser_with_odd_words() -> argparse.ArgumentParser:
    parser = build_parser()
    commands = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
    odd = commands.add_parser("odd", help='it\'s 50%% of "$HOME" `x` in Łódź \\')
    odd.add_argument("word", choices=ODD_WORDS)
    return parser


def _shell(*names: str) -> str:
    """Return a shell that can run here. On Windows a ``bash.exe`` without a Linux system behind it only fails."""
    for path in filter(None, map(shutil.which, names)):
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            if subprocess.run([path, "-c", "echo ok"], capture_output=True, timeout=60).stdout.strip() == b"ok":
                return path
    raise unittest.SkipTest(f"{names[0]} is not installed")


class ScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = _parser_with_odd_words()
        self.scripts = {shell: build_script(self.parser, shell) for shell in SHELLS}

    def assert_in_every_script(self, line: str) -> None:
        for shell, script in self.scripts.items():
            with self.subTest(shell=shell, line=line):
                self.assertIn(f"'{line}|", script)

    def test_every_command_is_in_every_script(self) -> None:
        places = [place.rpartition(" ") for place, _ in _commands(self.parser, "reels")]
        self.assertIn(("reels webhook", " ", "serve"), places)
        for above, _, name in places[1:]:
            self.assert_in_every_script(f"{above}|{name}")

    def test_every_option_and_its_values_are_in_every_script(self) -> None:
        for place, command in _commands(build_parser(), "reels"):
            for action in command._actions:
                for option in action.option_strings:
                    self.assert_in_every_script(f"{place}|{option}")
                    for value in action.choices or ():
                        self.assert_in_every_script(f"{place} {option}|{value}")

    def test_script_is_plain_text_that_every_shell_reads(self) -> None:
        for shell, script in self.scripts.items():
            with self.subTest(shell=shell):
                self.assertTrue(script.isascii())
                self.assertNotIn("@TABLE@", script)

    def test_script_and_documentation_have_the_same_two_lines(self) -> None:
        guide = (ROOT / "docs" / "architecture" / "02-pipeline.md").read_text("utf-8")
        for shell, script in self.scripts.items():
            lines = [line.removeprefix("#   ") for line in script.splitlines() if line.startswith("#   ")]
            with self.subTest(shell=shell):
                self.assertEqual(len(lines), 2)
                self.assertIn(f"\n```{shell}\n{'\n'.join(lines)}\n```\n", guide)


class ShellTests(unittest.TestCase):
    """Ask real shells. They have no ``PATH``, so an answer that starts Python or another program is empty."""

    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in PROJECTS:
            (self.folder / name).mkdir(parents=True)

    def check(self, shell: str, program: list[str], file: str, setup: str, lines: list[str]) -> None:
        suffix = Path(file).suffix
        script = build_script(_parser_with_odd_words(), shell)
        (self.folder / f"script{suffix}").write_text(script, encoding="utf-8", newline="\n")
        (self.folder / file).write_text("\n".join([setup, *lines, ""]), encoding="utf-8", newline="\n")
        run = subprocess.run([*program, file], cwd=self.folder, capture_output=True, timeout=120, encoding="utf-8")
        self.assertEqual(run.stderr, "")
        answers = run.stdout.replace("work\\projects\\", "work/projects/").split("---\n")
        for words, answer in zip(CASES, answers, strict=False):
            with self.subTest(words=words):
                found = {line.partition("\t")[0] for line in answer.splitlines()}
                self.assertEqual({line.strip("'") for line in found}, CASES[words])
        self.assertEqual(len(answers), len(CASES) + 1)

    def test_bash(self) -> None:
        lines = [shlex.join(["answer", "reels", *words]) for words in CASES]
        self.check("bash", [_shell("bash"), "--noprofile", "--norc"], "ask", BASH, lines)

    def test_zsh(self) -> None:
        lines = [shlex.join(["answer", "reels", *words]) for words in CASES]
        self.check("zsh", [_shell("zsh"), "-f"], "ask", ZSH, lines)

    def test_fish(self) -> None:
        lines = [shlex.join(["answer", "reels", *words]) for words in CASES]
        self.check("fish", [_shell("fish"), "--no-config"], "ask", FISH, lines)

    def test_powershell(self) -> None:
        lines = [f"Get-Answer '{' '.join(['reels', *words])}'" for words in CASES]
        program = [_shell("pwsh", "powershell"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
        self.check("powershell", program, "ask.ps1", POWERSHELL, lines)


class CompletionCommandTests(unittest.TestCase):
    def test_script_has_no_windows_line_ends(self) -> None:
        command = [sys.executable, "-m", "reelskit", "completion", "bash"]
        environment = os.environ | {"PYTHONPATH": str(ROOT / "src")}
        output = subprocess.run(command, env=environment, capture_output=True, check=True, timeout=60).stdout
        self.assertEqual(output.decode(), build_script(build_parser(), "bash"))

    def test_json_has_the_script(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["completion", "fish", "--json"]), 0)
        self.assertEqual(json.loads(output.getvalue())["data"]["script"], build_script(build_parser(), "fish"))
