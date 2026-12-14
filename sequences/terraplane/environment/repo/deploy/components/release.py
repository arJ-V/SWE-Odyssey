"""Release marker: the release this deploy ships, in /tp/<env>/platform/release (the platform stacks
create the parameter; the release pipeline, here this component, owns its value); idempotent."""

from support import client, log

ORDER = 90

RELEASE = "2026.11.4"


def deploy() -> None:
    ssm = client("ssm")
    for env in ("dev", "prod"):
        ssm.put_parameter(Name=f"/tp/{env}/platform/release", Value=RELEASE, Type="String", Overwrite=True)
    log(f"release marker {RELEASE} in /tp/<env>/platform/release")
