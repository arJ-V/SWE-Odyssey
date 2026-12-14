"""planectl's report commands: one module per command, registered by planectl/cli.py.

    env diff <a> <b>        services whose stack code differs between two environments   (repository only)
    graph                   stacks, the outputs they read from each other, shared state  (repository only)
    waivers expiring        waivers past or near their expiry date, and unused ones      (repository only)
    inventory               what each state object holds, and whether it exists          (the account)
    drift                   managed attributes whose live values differ from the code    (the account)
    keys report             keys, aliases and bucket encryption our state holds          (the account)

None of them changes anything: not the repository, not a state object, not a live resource. The ones
that read the account need the same credentials as `planectl plan`; they print what runs, and their
--json-out reports are written outside the repository only (docs/runbooks/planectl-commands.md).

Every command that reads a stack's state object finds it with planectl.backend.state_key(stack), the
function `plan` and `apply` use, so a rule about state keys holds for these commands too; a stack whose
state key planectl refuses is reported as refused and its state is not read.

A command module defines

    WORD = "inventory"                  # the first word on the command line
    def register(sub) -> None           # adds its parser (and sub-parsers) to planectl's sub-parsers

and cli.py calls register_all() once, after its own commands. A command cli.py already defines keeps
cli.py's parser: the module's is skipped.
"""

from __future__ import annotations

import importlib

COMMANDS = ("env_diff", "graph", "waivers_expiring", "inventory", "drift", "keys_report")


def register_all(sub) -> list[str]:
    """Register every command module whose word planectl does not define already; returns the words
    registered, in COMMANDS order."""
    added = []
    for name in COMMANDS:
        module = importlib.import_module(f"{__name__}.{name}")
        if module.WORD in sub.choices:
            continue
        module.register(sub)
        added.append(module.WORD)
    return added
