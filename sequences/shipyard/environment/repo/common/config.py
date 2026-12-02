"""Service configuration: where it lives, how the pipeline resolves it, how a service reads it.

Configuration values are SSM parameters under /shipyard/<service>/<environment>/config/<key>.
The pipeline resolves the keys a service's manifest declares, hashes the result and hands it to
the service in its environment (SY_CONFIG, SY_CONFIG_HASH); a service reads it once, at start-up,
with load(). Secrets are never put in the environment: a service fetches them at start-up with
secret(), by name, from Secrets Manager (shipyard/<service>/<name>).
"""

from __future__ import annotations

import hashlib
import json
import os

from common import aws

ROOT = "/shipyard"


class ConfigError(Exception):
    """A declared key cannot be resolved for the target environment."""


def parameter_path(service: str, environment: str) -> str:
    return f"{ROOT}/{service}/{environment}/config/"


def secret_id(service: str, name: str) -> str:
    return f"shipyard/{service}/{name}"


# --- pipeline side ---------------------------------------------------------------------------------

def stored(service: str, environment: str) -> dict[str, str]:
    """Every parameter stored for the service in this environment, by key."""
    path = parameter_path(service, environment)
    response = aws.client("ssm").get_parameters_by_path(Path=path, Recursive=False)
    return {parameter["Name"][len(path):]: parameter["Value"] for parameter in response["Parameters"]}


def resolve(service: str, environment: str, keys: list[str]) -> dict[str, str]:
    """The value of every declared key, in the manifest's order; ConfigError names the missing ones."""
    values = stored(service, environment)
    missing = [key for key in keys if key not in values]
    if missing:
        raise ConfigError(f"{service}: no value in {parameter_path(service, environment)} for: {', '.join(missing)}")
    return {key: values[key] for key in keys}


def config_hash(resolved: dict) -> str:
    """The hash recorded with a release and handed to the service as SY_CONFIG_HASH."""
    return hashlib.sha256(json.dumps(resolved, separators=(",", ":")).encode()).hexdigest()


def environment_for(service: str, environment: str, resolved: dict) -> dict[str, str]:
    """The Lambda environment of a release: what the service needs to find itself and its configuration."""
    return {
        "SY_SERVICE": service,
        "SY_ENV": environment,
        "SY_CONFIG": json.dumps(resolved, separators=(",", ":")),
        "SY_CONFIG_HASH": config_hash(resolved),
        "AWS_ENDPOINT_URL": aws.ENDPOINT,
    }


# --- service side ----------------------------------------------------------------------------------

_loaded: dict | None = None
_secrets: dict[str, str] = {}


def load() -> dict:
    """The configuration this version was released with (read once per container)."""
    global _loaded
    if _loaded is None:
        _loaded = json.loads(os.environ.get("SY_CONFIG", "{}"))
    return _loaded


def get(key: str):
    return load()[key]


def secret(name: str) -> str:
    """The current value of one of the service's secrets (fetched once per container)."""
    if name not in _secrets:
        service = os.environ["SY_SERVICE"]
        _secrets[name] = aws.client("secretsmanager").get_secret_value(SecretId=secret_id(service, name))["SecretString"]
    return _secrets[name]


def fingerprint(value: str) -> str:
    """A short, non-reversible tag of a secret value, safe to show in diagnostics."""
    return hashlib.sha256(value.encode()).hexdigest()[:12]
