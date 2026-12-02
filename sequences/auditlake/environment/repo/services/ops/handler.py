"""al-ops: maintenance operations on the lake and the vault (docs/runbooks/operations.md).

Invoked with {"op": "<name>", ...parameters}. Each operation is a module in operations/ and is
found by listing that directory, so adding an operation is adding a file. The answer always
carries "op" and "status" ("ok" or "error") beside what the operation returns.
"""

import registry


def handle(event, context):
    return registry.dispatch(event or {})
