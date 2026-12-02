"""Shared layer mf-common: common/ published as a new layer version."""

import layer

ORDER = 10


def deploy() -> None:
    layer.publish()
