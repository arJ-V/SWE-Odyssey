"""Managed configuration in SSM (/fleetpulse/settings, /fleetpulse/models) and the device registry table."""

from pathlib import Path

import yaml

import support

ORDER = 10
ROOT = "/fleetpulse"


def _text(value) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def deploy() -> None:
    config_dir = Path(support.REPO) / "config"
    settings = yaml.safe_load((config_dir / "settings.yaml").read_text())["settings"]
    models = yaml.safe_load((config_dir / "models.yaml").read_text())["models"]
    # Parameters are created with the repository's value and then left alone: what operations
    # publish later (fleetctl config publish) survives a redeploy.
    wanted = {f"{ROOT}/config_version": "1"}
    for name, value in settings.items():
        wanted[f"{ROOT}/settings/{name}"] = _text(value)
    for model, values in models.items():
        for name, value in values.items():
            wanted[f"{ROOT}/models/{model}/{name}"] = _text(value)
    ssm = support.client("ssm")
    existing = set()
    for page in ssm.get_paginator("get_parameters_by_path").paginate(Path=ROOT, Recursive=True):
        existing |= {parameter["Name"] for parameter in page["Parameters"]}
    for name in sorted(set(wanted) - existing):
        ssm.put_parameter(Name=name, Value=wanted[name], Type="String")
    support.log(f"configuration: {len(settings)} settings, {len(models)} models, "
                f"{len(set(wanted) - existing)} parameter(s) created")
    support.ensure_table("devices", "device_id")
