"""How the report commands join planectl's command line (planectl/commands/__init__.py, cli.py)."""

from __future__ import annotations

import argparse
import importlib

import pytest

import planectl_testkit  # noqa: F401  (puts the repository on sys.path)
from planectl import cli, commands

WORDS = ["env", "graph", "waivers", "inventory", "drift", "keys"]


def parser_with_subcommands():
    parser = argparse.ArgumentParser(prog="planectl")
    return parser, parser.add_subparsers(dest="command", required=True, metavar="<command>")


def test_every_module_registers_its_word():
    _, sub = parser_with_subcommands()
    assert commands.register_all(sub) == WORDS
    assert set(WORDS) <= set(sub.choices)


def test_every_command_module_has_a_word_and_register():
    for name in commands.COMMANDS:
        module = importlib.import_module(f"planectl.commands.{name}")
        assert isinstance(module.WORD, str) and callable(module.register), name
        assert module.__doc__ and len(module.__doc__) > 200, f"{name} explains itself in its docstring (--help shows it)"


def test_a_command_planectl_defines_itself_keeps_its_parser():
    parser, sub = parser_with_subcommands()
    own = sub.add_parser("env", help="planectl's own")
    own.set_defaults(run="planectl's own")
    added = commands.register_all(sub)
    assert "env" not in added
    assert added == [w for w in WORDS if w != "env"]
    assert parser.parse_args(["env"]).run == "planectl's own"


def test_planectl_help_lists_the_commands(capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["--help"])
    assert stop.value.code == 0
    text = capsys.readouterr().out
    for word in WORDS:
        assert f"\n    {word} " in text, word


@pytest.mark.parametrize("argv", [["env", "diff", "--help"], ["graph", "--help"], ["waivers", "expiring", "--help"],
                                  ["inventory", "--help"], ["drift", "--help"], ["keys", "report", "--help"]])
def test_each_command_has_help(argv, capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(argv)
    assert stop.value.code == 0
    out = capsys.readouterr().out
    if argv[0] != "env":         # a planectl that defines `env` itself keeps its own parser (see above)
        assert "--json-out" in out


@pytest.mark.parametrize("argv", [["env"], ["waivers"], ["keys"], ["env", "diff", "dev"]])
def test_incomplete_commands_are_usage_errors(argv, capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(argv)
    assert stop.value.code == 2


def test_cli_imports_commands_package_once():
    assert cli.commands is commands
