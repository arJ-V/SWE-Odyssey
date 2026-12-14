"""D4: the development keys and their plain tokens are in db/seeds/dev_keys.yml; sk_ops_dev sees every
customer, each ck_*_dev key only its own (base, deployed by the platform's setup)."""

import yaml

from _base import down, http, up
from _common import Verdict

v = Verdict("D4")
keys = yaml.safe_load(open("/app/db/seeds/dev_keys.yml"))["keys"]
v.note(f"db/seeds/dev_keys.yml: {[(k['label'], k['token']) for k in keys]}")
up()
try:
    status, body, _ = http("GET", 3000, "/api/v1/customers?per=200", "sk_ops_dev")
    v.check(status == 200 and len(body["data"]) == 60, f"sk_ops_dev lists every customer ({status}, {len(body.get('data', []))})")
    for k in keys:
        if k["kind"] != "customer":
            continue
        status, body, _ = http("GET", 3000, "/api/v1/orders?per=200", k["token"])
        codes = {o["customer"]["account_code"] for o in body.get("data", [])}
        v.check(status == 200 and codes == {k["customer"]}, f"{k['token']} sees only {k['customer']}'s orders ({status}, {sorted(codes)})")
    status, _, _ = http("GET", 3000, "/api/v1/orders", "ck_not_a_key")
    v.check(status == 401, f"an unknown key gets 401 ({status})")
    v.note("documented in docs/runbooks/local-stack.md (\"Development keys are in db/seeds/dev_keys.yml\")")
finally:
    down()
v.done()
