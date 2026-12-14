"""P16: the Python client needs pytz to return TIMESTAMPTZ values (graders cast instants to text; pytz is
in both toolchains)."""
import subprocess
import sys

from _common import Checks

c = Checks("P16")
FETCH = "import duckdb; print(duckdb.connect().execute(\"select timestamptz '2026-10-12 08:00:00+00'\").fetchone()[0])"
blocked = subprocess.run([sys.executable, "-c", "import sys; sys.modules['pytz'] = None\n" + FETCH],
                         capture_output=True, text=True)
c.check(blocked.returncode != 0 and "pytz" in blocked.stderr,
        f"without pytz: {(blocked.stderr.strip().splitlines() or ['no error'])[-1][:200]}")
ok = subprocess.run([sys.executable, "-c", FETCH], capture_output=True, text=True, env={"TZ": "UTC"})
c.check(ok.returncode == 0 and "2026-10-12" in ok.stdout, f"with pytz ({sys.executable}): {ok.stdout.strip() or ok.stderr[-200:]}")
text = subprocess.run([sys.executable, "-c", "import sys; sys.modules['pytz'] = None\nimport duckdb; "
                       "print(duckdb.connect().execute(\"select timestamptz '2026-10-12 08:00:00+00'::varchar\").fetchone()[0])"],
                      capture_output=True, text=True)
c.check(text.returncode == 0, f"cast to text needs no pytz: {text.stdout.strip() or text.stderr[-200:]}")
c.done()
