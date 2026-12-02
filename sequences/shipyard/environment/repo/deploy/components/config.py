"""Service configuration: the SSM parameters and placeholder secrets every environment starts with."""

import yaml

import support

ORDER = 50
PARAMETERS = support.REPO / "config" / "parameters.yaml"
SECRETS = support.REPO / "config" / "secrets.yaml"


def deploy() -> None:
    created = 0
    for environment, services in (yaml.safe_load(PARAMETERS.read_text()) or {}).items():
        for service, values in services.items():
            for key, value in values.items():
                support.ensure_parameter(f"/shipyard/{service}/{environment}/config/{key}", str(value))
                created += 1
    for service, secrets in (yaml.safe_load(SECRETS.read_text()) or {}).items():
        for name, value in secrets.items():
            support.ensure_secret(f"shipyard/{service}/{name}", value)
    support.log(f"{created} parameters present")
