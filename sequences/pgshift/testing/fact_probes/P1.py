"""P1: role switching and the selector delay (PS-03, PS-05, PS-08).

Through the app's full middleware stack (Rack::MockRequest against Rails.application):
  - Rails' default Session context in this API-only app: a GET reads the replica; a POST's
    update_last_write_timestamp fails (no session store);
  - a resolver context keyed by API key (2 s delay): a GET reads the replica; a POST runs in the
    writing role and marks the key, whether or not it wrote; a GET by that key within 2 s runs in
    the writing role with prevent_writes; another key reads the replica; after 2 s the key reads the
    replica again; a GET never marks;
  - a write in the reading role raises ActiveRecord::ReadOnlyError; so does a write in a GET inside
    the window (writing role, prevent_writes); connected_to(role: :writing) inside a GET writes;
  - connected_to(role: :reading) in a POST reads the replica.
"""

from _common import Verdict
from _rails import app_copy, rails_env, runner

v = Verdict("P1")
app = app_copy()
L: dict = {}


def norm(text: str) -> str:
    return text.replace(" ", "").replace('"=>', '":')


def has(label, *frags, table=None):
    text = norm((table if table is not None else L).get(label, ""))
    return all(norm(f) in text for f in frags)



CODE = r"""
def call(method, path, key)
  env = Rack::MockRequest.env_for(path, method: method, "HTTP_AUTHORIZATION" => key)
  status, _h, body = Rails.application.call(env)
  text = +""; body.each { |b| text << b }; body.close if body.respond_to?(:close)
  [status, (JSON.parse(text) rescue text[0, 200])]
rescue => e
  [:raised, "#{e.class}: #{e.message.lines.first.strip}"]
end
def show(label, r) = puts("#{label} => #{r.inspect}")
case ENV["SELECTOR"]
when "session"
  show "session GET", call("GET", "/probe/role", "K1")
  show "session POST", call("POST", "/probe/role", "K1")
when "key"
  show "GET K1 (cold)", call("GET", "/probe/role", "K1")
  show "POST K1", call("POST", "/probe/role", "K1")
  show "GET K1 at once", call("GET", "/probe/role", "K1")
  show "GET K2 (other key)", call("GET", "/probe/role", "K2")
  show "GET K1 write within window", call("GET", "/probe/write_in_get?id=1", "K1")
  show "GET K1 forced writing stamp within window", call("GET", "/probe/forced_writing_stamp?id=1", "K1")
  sleep 2.1
  show "GET K1 after 2.1s", call("GET", "/probe/role", "K1")
  show "GET K1 write in reading role", call("GET", "/probe/write_in_get?id=1", "K1")
  show "GET K1 forced writing stamp in reading role", call("GET", "/probe/forced_writing_stamp?id=1", "K1")
  show "GET K1 again (a GET never marks)", call("GET", "/probe/role", "K1")
  show "POST K3 forced reading", call("POST", "/probe/forced_reading", "K3")
end
"""

routes = open(f"{app}/config/routes.rb").read().replace(
    'get "probe/forced_reading"', 'post "probe/forced_reading", to: "probe#forced_reading"\n  get "probe/forced_reading"')
open(f"{app}/config/routes.rb", "w").write(routes)

out = runner(app, CODE, rails_env("db", SELECTOR="session"))
v.note("default Session context:\n      " + "\n      ".join(ln for ln in out.stdout.strip().splitlines()
                                                          if " => " in ln or "DisabledSessionError" in ln))
lines = dict(ln.split(" => ", 1) for ln in out.stdout.strip().splitlines() if " => " in ln)
v.check(has("session GET", '"in_recovery":true', table=lines),
        "Session context: a cold GET reads the replica")
v.check("ActionDispatch::Request::Session::DisabledSessionError" in out.stdout and lines.get("session POST", "").startswith("[500"),
        "Session context in an API-only app: every non-GET request answers 500 after its action ran: the mark "
        "(in an ensure) raises ActionDispatch::Request::Session::DisabledSessionError")

out = runner(app, CODE, rails_env("db", SELECTOR="key"))
v.note("key context:\n      " + out.stdout.strip().replace("\n", "\n      ") + " " + out.stderr.strip()[-200:])
L = dict(ln.split(" => ", 1) for ln in out.stdout.strip().splitlines() if " => " in ln)


v.check(has("GET K1 (cold)", '"role":"reading"', '"in_recovery":true'), "a cold GET runs in the reading role on the replica")
v.check(has("POST K1", '"role":"writing"', '"in_recovery":false'), "a POST runs in the writing role")
v.check(has("GET K1 at once", '"role":"writing"', '"prevent_writes":true', '"in_recovery":false'),
        "the same key's GET within 2 s: writing role, prevent_writes, primary")
v.check(has("GET K2 (other key)", '"in_recovery":true'), "another key's GET reads the replica")
v.check(has("GET K1 after 2.1s", '"in_recovery":true'), "after 2 s the key reads the replica again")
v.check(has("GET K1 again (a GET never marks)", '"in_recovery":true'), "a GET never marks the key")
v.check(has("GET K1 write in reading role", "ActiveRecord::ReadOnlyError", "Write query attempted while in readonly mode"),
        "a write in the reading role raises ReadOnlyError ('Write query attempted while in readonly mode')")
v.check(has("GET K1 write within window", "ActiveRecord::ReadOnlyError"),
        "a write in a GET inside the window (writing role, prevent_writes) raises ReadOnlyError too")
v.check(has("GET K1 forced writing stamp in reading role", '"ok":true') and has("GET K1 forced writing stamp within window", '"ok":true'),
        "connected_to(role: :writing) inside a GET writes, in and out of the window")
v.check(has("POST K3 forced reading", '"in_recovery":true'), "connected_to(role: :reading) in a POST reads the replica")
v.done()
