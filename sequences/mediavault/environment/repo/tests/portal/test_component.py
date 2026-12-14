"""The portal's component, role and reference page agree with its function.

- The component publishes exactly the routes the function answers, and docs/portal-api.md lists them
  and every error code the function can answer with.
- Routes of other components (`PORTAL_ROUTES`) are added, checked and published as the component's
  docstring says.
- The role reads the catalog and the tenant table and nothing else, and covers every call the
  function makes.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import types
import unittest
from pathlib import Path

from tests.portal import portal_env

REPO = portal_env.REPO
COMPONENT = REPO / "deploy" / "components" / "portal_api.py"
DOC = REPO / "docs" / "portal-api.md"
ROLE = REPO / "iam" / "mv-portal-role.json"


def load_component():
    deploy_dir = str(REPO / "deploy")
    if deploy_dir not in sys.path:
        sys.path.insert(0, deploy_dir)
    spec = importlib.util.spec_from_file_location("portal_api_under_test", COMPONENT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def contributor(name: str, routes, revision=1, order=75):
    module = types.SimpleNamespace(ORDER=order, deploy=lambda: None)
    if routes is not None:
        module.PORTAL_ROUTES = routes
    if revision is not None:
        module.PORTAL_REVISION = revision
    return module


class RoutesAgree(unittest.TestCase):
    def setUp(self):
        portal_env.install()
        self.handler = portal_env.load()
        self.component = load_component()

    def tearDown(self):
        portal_env.unload()
        portal_env.uninstall()

    def test_the_component_publishes_what_the_function_answers(self):
        published = {(r["method"], r["path"]) for r in self.component.ROUTES}
        self.assertEqual(published, set(self.handler.ROUTES))
        self.assertTrue(all(r["function"] == self.component.FUNCTION for r in self.component.ROUTES))
        self.assertIsInstance(self.component.REVISION, int)

    def test_the_function_says_no_route_for_anything_else(self):
        status, body = portal_env.call(self.handler, "DELETE", "/assets/{id}", params={"id": "ast-1"})
        self.assertEqual((status, body["error"]), (404, "no_route"))

    def test_the_reference_page_lists_every_route(self):
        text = DOC.read_text()
        table = text.split("## Routes", 1)[1].split("###", 1)[0]
        listed = set(re.findall(r"^\| `(GET|POST|PUT|DELETE) ([^`]+)` \|", table, re.M))
        self.assertEqual(listed, set(self.handler.ROUTES))
        for method, path in self.handler.ROUTES:
            self.assertIn(f"### `{method} {path}`", text, "a section per route")

    def test_the_reference_page_lists_every_error_code(self):
        raised = set()
        for path in (REPO / "services" / "portal").glob("*.py"):
            source = path.read_text()
            raised |= set(re.findall(r"ApiError\(\s*\d{3},\s*\"([a-z_]+)\"", source))
            raised |= set(re.findall(r"http\.ApiError\(400, \"([a-z_]+)\"", source))
        raised |= {"tenant_required"}                                  # common/http.py, for every tenant API
        self.assertIn("bad_query", raised)
        table = DOC.read_text().split("**Errors.**", 1)[1].split("**Query parameters.**", 1)[0]
        documented = set(re.findall(r"\| `([a-z_]+)` \|", table))
        self.assertEqual(raised | {"internal"}, documented)


class Contributions(unittest.TestCase):
    def setUp(self):
        self.component = load_component()

    def test_the_repositorys_components_contribute_consistently(self):
        found = self.component.contributions()
        for name, (routes, revision) in found.items():
            self.assertGreaterEqual(revision, 1, name)
            self.assertTrue(routes, name)

    def test_contributed_routes_are_added_and_the_revision_records_them(self):
        found = self.component.contributions({
            "shares": contributor("shares", [{"method": "post", "path": "/assets/{id}/shares", "function": "mv-shares"}], 2),
            "search": contributor("search", [{"method": "GET", "path": "/search", "function": "mv-search"}], 1),
            "plain": types.SimpleNamespace(ORDER=10, deploy=lambda: None),
        })
        self.assertEqual(sorted(found), ["search", "shares"])
        routes = self.component.all_routes(found)
        self.assertIn({"method": "POST", "path": "/assets/{id}/shares", "function": "mv-shares"}, routes)
        self.assertEqual(routes[:len(self.component.ROUTES)], self.component.ROUTES)
        self.assertEqual(self.component.published_revision(found),
                         f"{self.component.REVISION}+search.1+shares.2")
        self.assertEqual(self.component.published_revision({}), str(self.component.REVISION))

    def refused(self, modules: dict, words: str):
        with self.assertRaises(self.component.ContributionError) as caught:
            self.component.contributions(modules)
        self.assertIn(words, str(caught.exception))

    def test_a_route_the_portal_answers_is_refused(self):
        self.refused({"x": contributor("x", [{"method": "GET", "path": "/assets", "function": "mv-x"}])},
                     "already a route of portal")

    def test_two_contributors_may_not_take_the_same_route(self):
        route = {"method": "POST", "path": "/assets/{id}/things", "function": "mv-a"}
        self.refused({"a": contributor("a", [route]), "b": contributor("b", [dict(route, function="mv-b")])},
                     "already a route of a")

    def test_a_contributor_must_deploy_first_and_carry_a_revision(self):
        route = [{"method": "POST", "path": "/assets/{id}/things", "function": "mv-a"}]
        self.refused({"a": contributor("a", route, order=self.component.ORDER)}, "ORDER below")
        self.refused({"a": contributor("a", route, revision=None)}, "PORTAL_REVISION")
        self.refused({"a": contributor("a", route, revision=0)}, "PORTAL_REVISION")

    def test_routes_onto_the_portals_function_and_malformed_routes_are_refused(self):
        self.refused({"a": contributor("a", [{"method": "GET", "path": "/x", "function": "mv-portal"}])},
                     "belong in this component")
        for bad in ({"method": "FETCH", "path": "/x", "function": "mv-a"}, {"method": "GET", "path": "x", "function": "mv-a"},
                    {"method": "GET", "path": "/x"}, {"method": "GET", "path": "/x", "function": "mv-a", "mock": {}}):
            self.refused({"a": contributor("a", [bad])}, "not a route of a function")

    def test_deploy_hands_api_gateway_every_route_and_the_combined_revision(self):
        calls = {}
        support = sys.modules["support"]
        saved = {name: getattr(support, name) for name in
                 ("ensure_function_role", "ensure_function", "ensure_rest_api", "publish_stage")}
        try:
            support.ensure_function_role = lambda role: calls.setdefault("role", role) and "arn:role"
            support.ensure_function = lambda name, **kwargs: calls.update(function=name, code=kwargs["code"])
            support.ensure_rest_api = lambda name, routes: calls.update(api=name, routes=routes) or "api-1"
            support.publish_stage = lambda api_id, revision, stage: calls.update(revision=revision, stage=stage)
            self.component.contributions = lambda modules=None: {
                "shares": ([{"method": "POST", "path": "/assets/{id}/shares", "function": "mv-shares"}], 3)}
            self.component.deploy()
        finally:
            for name, value in saved.items():
                setattr(support, name, value)
        self.assertEqual(calls["role"], "mv-portal-role")
        self.assertEqual((calls["function"], calls["api"], calls["stage"]), ("mv-portal", "PortalAPI", "prod"))
        self.assertEqual(len(calls["routes"]), len(self.component.ROUTES) + 1)
        self.assertEqual(calls["revision"], f"{self.component.REVISION}+shares.3")
        self.assertTrue(calls["code"].startswith(b"PK"), "a zip")


class Role(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads(ROLE.read_text())

    def actions(self) -> dict[str, set[str]]:
        found: dict[str, set[str]] = {}
        for statement in self.policy["Statement"]:
            self.assertEqual(statement["Effect"], "Allow")
            resources = statement["Resource"] if isinstance(statement["Resource"], list) else [statement["Resource"]]
            for resource in resources:
                found.setdefault(resource.rsplit("/", 1)[-1], set()).update(statement["Action"])
        return found

    def test_the_role_reads_the_catalog_and_the_tenant_table_only(self):
        actions = self.actions()
        self.assertEqual(set(actions), {"assets", "tenants"})
        everything = set().union(*actions.values())
        self.assertTrue(all(a.startswith("dynamodb:") for a in everything), everything)
        self.assertFalse(everything & {"dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem",
                                       "dynamodb:BatchWriteItem", "dynamodb:TransactWriteItems", "dynamodb:Scan"})

    def test_the_role_covers_every_call_the_function_makes(self):
        calls = set()
        for path in (REPO / "services" / "portal").glob("*.py"):
            calls |= set(re.findall(r"dynamodb\(\)\.([a-z_]+)\(", path.read_text()))
        # common/ functions the portal calls
        calls |= {"get_item"}       # assets.get, tenants.get
        wanted = {"dynamodb:" + "".join(part.title() for part in call.split("_")) for call in calls}
        granted = set().union(*self.actions().values())
        self.assertTrue(wanted <= granted, wanted - granted)
        self.assertIn("dynamodb:Query", wanted)
        self.assertIn("dynamodb:BatchGetItem", wanted)

    def test_the_function_reaches_no_other_service(self):
        for path in (REPO / "services" / "portal").glob("*.py"):
            source = path.read_text()
            for client in re.findall(r"aws\.(?:client\(\"([a-z0-9]+)\"\)|([a-z0-9]+)\(\))", source):
                name = client[0] or client[1]
                self.assertIn(name, ("dynamodb",), f"{path.name} uses {name}")


if __name__ == "__main__":
    unittest.main()
