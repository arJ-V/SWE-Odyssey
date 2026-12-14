"""D6: staff reports (GET /api/v1/reports/orders_by_region) read in one REPEATABLE READ transaction;
how long one takes on the seeded data (the design says about a second; up to half a minute over a year
of production orders)."""

import statistics

from _base import app_env, sh
from _common import Verdict

v = Verdict("D6")
script = r'''
sql = []
ActiveSupport::Notifications.subscribe("sql.active_record") { |*, p| sql << p[:sql] unless p[:name] == "SCHEMA" }
env = Rack::MockRequest.env_for("/api/v1/reports/orders_by_region?since=2025-01-01T00:00:00Z", "HTTP_AUTHORIZATION" => "Bearer sk_ops_dev")
times = 5.times.map do
  sql.clear
  t = Process.clock_gettime(Process::CLOCK_MONOTONIC)
  status, = Rails.application.call(env)
  raise "status #{status}" unless status == 200
  Process.clock_gettime(Process::CLOCK_MONOTONIC) - t
end
report = sql.reject { |s| s =~ /crateline\.actor|api_keys/ }
puts "TIMES #{times.map { |t| t.round(3) }.join(' ')}"
puts "SQL #{report.map { |s| s[0, 48].tr("\n", ' ') }.join(' | ')}"
'''
r = sh(["bin/rails", "runner", script], env=app_env("web"), timeout=300)
out = r.stdout + r.stderr
times = [float(x) for x in next((l for l in out.splitlines() if l.startswith("TIMES ")), "TIMES").split()[1:]]
sqls = next((l for l in out.splitlines() if l.startswith("SQL ")), "")
v.note(f"report SQL in order: {sqls[:600]}")
v.check(bool(times), f"the report answers 200 as sk_ops_dev ({out[-300:] if not times else 'ok'})")
v.check("BEGIN ISOLATION LEVEL REPEATABLE READ" in sqls and sqls.count("COMMIT") == 1,
        "its reads run in one REPEATABLE READ transaction")
if times:
    med = statistics.median(times)
    v.note(f"five runs over the seeded data (6,000 orders, 19,000 lines), seconds: {times}; median {med:.3f}")
    if med < 0.5:
        v.narrower(f"a run takes {med:.2f} s on the seeded data, not about a second: too short to stand in for a long "
                   f"replica reader, which PS-06's grader holds itself (as its ticket says)")
v.done()
