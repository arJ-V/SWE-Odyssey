"""ping: answers with the operations this deployment knows."""

import registry

NAME = "ping"
SUMMARY = "list the operations"


def run(request: dict) -> dict:
    found = registry.all_operations()
    return {"operations": {name: found[name].SUMMARY for name in sorted(found)}}
