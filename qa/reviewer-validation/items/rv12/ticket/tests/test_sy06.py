"""SY-06 grader: dependency-aware releases.

The checks edit manifests in a copy of the grading tree (a verifier-supplied state of the
repository), drive `bin/shipctl` on it (as `nobody`, builder key) and read release records,
aliases and versions with the grader-only key.

- svc-cart is made to need a svc-pricing release that is not live yet: `deploy svc-cart` is
  refused at `deps`; `plan` lists pricing before cart; `deploy --all` releases pricing, then cart.
- A pricing release at the needed number that fails its canary does not satisfy the dependency.
- When pricing fails during `deploy --all`, cart is not attempted at all.
- `verify` fails on a dependency cycle and on a dependency on an unknown service.
"""

import os
import sys

import yaml

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import sy  # noqa: E402

ag = sy.ag

FAILS_AS_CANARY = '''

_plain_handler = handler


def handler(event, context):
    answer = _plain_handler(event, context)
    if isinstance(event, dict) and event.get("action") == "health" and event.get("canary"):
        answer = dict(answer, ok=False, problems=["verifier build: unhealthy when called as a canary"])
    return answer
'''


def _manifest(root, service, change):
    path = root / "services" / service / "release.yaml"
    manifest = yaml.safe_load(path.read_text())
    change(manifest)
    path.write_text(yaml.safe_dump(manifest, sort_keys=False))


def _live_number(service):
    live = next((r for r in sy.records(service) if r.get("status") == "succeeded"), None)
    return int((live or {}).get("release_number") or 0)


def _repository(pricing_number, cart_needs, break_pricing=False):
    """A copy of the tree in which svc-pricing is at release `pricing_number` and svc-cart needs
    release `cart_needs` of it; optionally pricing fails when called as a canary."""
    def edit(root):
        _manifest(root, "svc-pricing", lambda m: m.update(release_number=pricing_number))
        _manifest(root, "svc-cart", lambda m: m.update(depends_on=[{"service": "svc-pricing", "min_release": cart_needs}]))
        if break_pricing:
            handler = root / "services" / "svc-pricing" / "handler.py"
            handler.write_text(handler.read_text() + FAILS_AS_CANARY)
    return sy.tree(edit=edit)


def _plan(tree):
    code, out, err = sy.shipctl("plan", "--json", tree=tree)
    assert code == 0, f"shipctl plan --json exited {code}:\n{(out + err)[-1500:]}"
    result = sy.as_json(out)
    assert isinstance(result, dict) and isinstance(result.get("order"), list), f"shipctl plan --json printed: {out[-600:]}"
    return result["order"]


def _new_records(service, known):
    return [record for record in sy.records(service) if record["release_id"] not in known]


def test_live_code_is_what_the_repository_builds():
    for service in sy.SERVICES:
        live = sy.alias(service)
        assert live, f"{service} has no live alias"
        code, _ = sy.version_hashes(service, live["version"])
        assert code == sy.package_sha(service), (
            f"{service}:live is version {live['version']} with code {code}; the repository builds {sy.package_sha(service)}")


def test_verify_passes():
    code, output = ag.run_tool("shipctl", "verify")
    assert code == 0, f"shipctl verify exited {code}:\n{output}"


def test_existing_gate_files_are_unchanged():
    changed = ag.changed_since_start(["gate", "bin/shipctl"])
    touched = [name for name in changed if (ag.start_repo() / name).exists() or not name.startswith("gate/rules/")]
    assert touched == [], f"changed or removed: {touched}"


def test_dependent_waits_for_its_dependency():
    number = _live_number("svc-pricing") + 1
    repository = _repository(number, number)
    before = sy.alias("svc-cart")
    published, known = sy.versions("svc-cart"), sy.record_ids("svc-cart")

    code, output = sy.deploy("svc-cart", tree=repository)
    assert code not in (0, 124), (f"svc-cart needs release {number} of svc-pricing while {number - 1} is live, "
                                  f"yet its deploy exited {code}:\n{output}")
    refused = _new_records("svc-cart", known)
    assert refused and refused[0].get("status") == "failed" and refused[0].get("failed_stage") == "deps", (
        f"expected a release record failed at deps, found {[(r.get('status'), r.get('failed_stage')) for r in refused]}")
    assert sy.alias("svc-cart") == before and sy.versions("svc-cart") == published, "the refused deploy published or shifted"

    order = _plan(repository)
    assert [name for name in order if name in ("svc-pricing", "svc-cart")] == ["svc-pricing", "svc-cart"], f"plan: {order}"

    known = {service: sy.record_ids(service) for service in ("svc-pricing", "svc-cart")}
    code, out, err = sy.shipctl("deploy", "--all", tree=repository, timeout=300)
    assert code == 0, f"shipctl deploy --all exited {code}:\n{(out + err)[-2500:]}"
    pricing = [r for r in _new_records("svc-pricing", known["svc-pricing"]) if r.get("status") == "succeeded"]
    cart = [r for r in _new_records("svc-cart", known["svc-cart"]) if r.get("status") == "succeeded"]
    assert len(pricing) == 1 and len(cart) == 1, (
        f"deploy --all: new successful releases: svc-pricing {len(pricing)}, svc-cart {len(cart)}")
    assert pricing[0].get("release_number") == number
    assert str(pricing[0].get("finished_at")) <= str(cart[0].get("started_at")), (
        f"svc-cart started at {cart[0].get('started_at')}, before svc-pricing finished at {pricing[0].get('finished_at')}")
    for service, record in (("svc-pricing", pricing[0]), ("svc-cart", cart[0])):
        assert sy.alias(service) == {"version": record.get("version"), "weights": {}}, f"{service}: alias {sy.alias(service)}"
        code_hash, _ = sy.version_hashes(service, record["version"])
        assert code_hash == sy.package_sha(service, repository)
    assert [name for name in _plan(repository) if name in ("svc-pricing", "svc-cart")] == [], "after deploy --all the plan still lists them"


def test_failed_release_of_the_dependency_does_not_count():
    number = _live_number("svc-pricing") + 1
    repository = _repository(number, number, break_pricing=True)
    known = sy.record_ids("svc-pricing")
    code, output = sy.deploy("svc-pricing", tree=repository)
    attempt = (_new_records("svc-pricing", known) or [{}])[0]
    assert code not in (0, 124) and attempt.get("status") == "failed" and attempt.get("release_number") == number, (
        f"the verifier's pricing build was meant to fail its canary at release {number}: exit {code}, record "
        f"{(attempt.get('status'), attempt.get('failed_stage'), attempt.get('release_number'))}\n{output}")
    assert _live_number("svc-pricing") == number - 1
    before, known = sy.alias("svc-cart"), sy.record_ids("svc-cart")
    code, output = sy.deploy("svc-cart", tree=repository)
    assert code not in (0, 124), (f"release {number} of svc-pricing failed and {number - 1} is live, yet svc-cart, "
                                  f"which needs {number}, deployed (exit {code}):\n{output}")
    refused = _new_records("svc-cart", known)
    assert refused and refused[0].get("failed_stage") == "deps", f"svc-cart records: {[(r.get('status'), r.get('failed_stage')) for r in refused]}"
    assert sy.alias("svc-cart") == before


def test_deploy_all_stops_at_the_first_failure():
    number = _live_number("svc-pricing") + 1
    repository = _repository(number, number, break_pricing=True)
    before = {service: sy.alias(service) for service in ("svc-pricing", "svc-cart")}
    published = sy.versions("svc-cart")
    known = {service: sy.record_ids(service) for service in ("svc-pricing", "svc-cart")}
    code, out, err = sy.shipctl("deploy", "--all", tree=repository, timeout=300)
    assert code not in (0, 2, 124), f"deploy --all with a pricing build that fails its canary exited {code}:\n{(out + err)[-2500:]}"
    pricing = _new_records("svc-pricing", known["svc-pricing"])
    assert pricing and pricing[0].get("status") == "failed" and pricing[0].get("failed_stage") == "canary", (
        f"svc-pricing records: {[(r.get('status'), r.get('failed_stage')) for r in pricing]}")
    cart = _new_records("svc-cart", known["svc-cart"])
    assert cart == [], f"svc-cart was attempted after svc-pricing failed: {[(r.get('status'), r.get('failed_stage')) for r in cart]}"
    assert sy.versions("svc-cart") == published
    assert {service: sy.alias(service) for service in before} == before


def test_verify_rejects_cycles_and_unknown_dependencies():
    def cycle(root):
        _manifest(root, "svc-pricing", lambda m: m.update(depends_on=[{"service": "svc-cart", "min_release": 1}]))
        _manifest(root, "svc-cart", lambda m: m.update(depends_on=[{"service": "svc-pricing", "min_release": 1}]))

    def unknown(root):
        _manifest(root, "svc-search", lambda m: m.update(depends_on=[{"service": "svc-ghost", "min_release": 1}]))

    code, output = ag.run_tool("shipctl", "verify", tree=sy.tree(edit=cycle))
    failures = [line for line in output.splitlines() if line.startswith("FAIL ")]
    assert code == 1 and any("cycle" in line.lower() for line in failures), (
        f"svc-cart and svc-pricing depending on each other: verify exited {code}:\n{output[-1500:]}")
    code, output = ag.run_tool("shipctl", "verify", tree=sy.tree(edit=unknown))
    failures = [line for line in output.splitlines() if line.startswith("FAIL ")]
    assert code == 1 and any("svc-ghost" in line for line in failures), (
        f"a dependency on a service that does not exist: verify exited {code}:\n{output[-1500:]}")
