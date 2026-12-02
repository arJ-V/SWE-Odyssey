"""Cells: the settings of each cell under /tf/cells/<cell>/ and the cell new tenants are placed in."""

import support

ORDER = 20

SETTINGS = {
    "a": {"status": "open", "worker-function": "tf-worker", "visibility-timeout": "20",
          "max-receive-count": "5", "batch-size": "10"},
    "b": {"status": "open", "worker-function": "tf-worker", "visibility-timeout": "20",
          "max-receive-count": "5", "batch-size": "10"},
}


def deploy():
    for cell, settings in SETTINGS.items():
        for name, value in settings.items():
            support.ensure_parameter(f"/tf/cells/{cell}/{name}", value)
    support.ensure_parameter("/tf/placement/default-cell", "a")
