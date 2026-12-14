"""gktoken: gatekeep tokens for partners' integrations.

    import gktoken
    info = gktoken.inspect(token)                    # what the token claims (no key needed)
    child = gktoken.attenuate(token, {"scopes": ["orders:read"], "prefix": "/t/t-acme/orders",
                                      "label": "nightly-report"})

A child can only be used for what its caveat allows. It is minted by the gateway's child endpoint
(``GK_GATEWAY``, or ``Client(gateway)``); see sdk/README.md.
"""
from .caveat import Caveat
from .client import Client, attenuate, default_client
from .errors import CaveatInvalid, GatewayError, GkTokenError, TokenInvalid
from .token import TokenInfo, inspect, is_token

__version__ = "0.3.0"

__all__ = [
    "Caveat",
    "CaveatInvalid",
    "Client",
    "GatewayError",
    "GkTokenError",
    "TokenInfo",
    "TokenInvalid",
    "attenuate",
    "default_client",
    "inspect",
    "is_token",
]
