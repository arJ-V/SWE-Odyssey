"""Object storage: the buckets declared in deploy/buckets.yaml."""

import yaml

import support

ORDER = 30


def buckets() -> dict:
    return yaml.safe_load((support.REPO / "deploy" / "buckets.yaml").read_text())


def deploy():
    for name, settings in buckets().items():
        key = support.ensure_kms_alias(settings["encryption"]) if settings.get("encryption") else None
        support.ensure_bucket(name, versioned=bool(settings.get("versioned")), kms_key=key)
