"""One-off migrations of live tenants: runs every module in deploy/migrations/, in name order.

A migration is a module with a `run()` function that brings existing tenants in line with a change
the repository has made to what a tenant is. It must be safe to run on every deploy: a tenant that
is already in line is left alone.
"""

import importlib.util

import support

ORDER = 95


def deploy():
    for path in sorted((support.REPO / "deploy" / "migrations").glob("[0-9]*.py")):
        spec = importlib.util.spec_from_file_location(f"migrations.{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        support.log(f"migration {path.stem}")
        module.run()
