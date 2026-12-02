"""The shared layer: common/ packaged and published as a version of mf-common."""

from __future__ import annotations

import support

NAME = "mf-common"
SOURCE = support.REPO / "common"
_published: list[int] = []


def build() -> bytes:
    return support.package_layer(SOURCE)


def version_arn(version: int) -> str:
    return f"arn:aws:lambda:{support.REGION}:{support.account_id()}:layer:{NAME}:{version}"


def latest_version() -> int | None:
    versions = support.client("lambda").list_layer_versions(LayerName=NAME).get("LayerVersions", [])
    return max((v["Version"] for v in versions), default=None)


def publish() -> int:
    """The layer version for this deploy run: common/ as it is now, published once per run."""
    if not _published:
        made = support.client("lambda").publish_layer_version(
            LayerName=NAME, Description="shared code of the pricing service (common/)",
            Content={"ZipFile": build()}, CompatibleRuntimes=["python3.11"])
        _published.append(made["Version"])
        support.log(f"published {NAME}:{made['Version']}")
    return _published[0]
