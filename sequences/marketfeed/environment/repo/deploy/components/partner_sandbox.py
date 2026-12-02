"""Partner sandbox: function mf-partner-sandbox, the stand-in for partner endpoints in this account."""

import functions

ORDER = 70


def deploy() -> None:
    for name in functions.of_component("partner_sandbox"):
        functions.deploy(name)
