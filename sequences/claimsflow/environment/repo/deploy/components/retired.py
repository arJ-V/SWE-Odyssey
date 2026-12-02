"""Retired resources: removes what an earlier release deployed and this one no longer has."""

import support

ORDER = 95

# Deleting a component's file only stops it from being deployed; what it created stays in the
# account until it is named here. Functions go together with their role (<function>-role).
FUNCTIONS: tuple[str, ...] = ()
QUEUES: tuple[str, ...] = ()


def deploy() -> None:
    for name in FUNCTIONS:
        support.remove_function(name)
        support.remove_role(f"{name}-role")
    for name in QUEUES:
        support.remove_queue(name)
    support.log(f"retired: {len(FUNCTIONS)} function(s), {len(QUEUES)} queue(s) named")
