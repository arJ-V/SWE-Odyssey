"""Release steps: the function mv-release, then every step of deploy/releases/ not yet recorded.

Runs last, so a step finds every resource of this deploy in place. See
docs/adr/0011-release-steps.md.
"""

import re

import support

ORDER = 99
FUNCTION = "mv-release"
DIRECTORY = support.REPO / "deploy" / "releases"
STEP = re.compile(r"^(\d{4})_[a-z0-9_]+$")


def steps() -> list[str]:
    names = sorted(p.stem for p in DIRECTORY.glob("*.py") if STEP.match(p.stem))
    numbers = [STEP.match(name).group(1) for name in names]
    duplicates = sorted({n for n in numbers if numbers.count(n) > 1})
    if duplicates:
        raise SystemExit(f"release steps share a number: {', '.join(duplicates)}")
    return names


def recorded() -> dict[str, str]:
    """number -> step name, as recorded in this environment."""
    found, args = {}, {"TableName": "ops_applied", "ConsistentRead": True}
    while True:
        page = support.client("dynamodb").scan(**args)
        for item in page.get("Items", []):
            found[item["number"]["S"]] = item["name"]["S"]
        if "LastEvaluatedKey" not in page:
            return found
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def deploy():
    role = support.ensure_function_role("mv-release-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(DIRECTORY),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=900, memory=512)
    done = recorded()
    for name in steps():
        number = STEP.match(name).group(1)
        if number in done:
            if done[number] != name:
                raise SystemExit(f"release step {name}: number {number} is already taken by {done[number]} in this "
                                 "environment; numbers are never reused (docs/adr/0011-release-steps.md)")
            continue
        support.log(f"release step {name}")
        result = support.invoke(FUNCTION, {"action": "apply", "step": name}, timeout=900)
        support.log(f"release step {name}: {result}")
