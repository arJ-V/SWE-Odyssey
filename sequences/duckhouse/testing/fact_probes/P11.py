"""P11: {{ env_var(...) }} and {{ var(...) }} inside a source's meta.external_location are rendered, and
re-rendered when the variable changes (partial parsing included); a project variable whose value holds
Jinja is not rendered there."""
import tempfile
from pathlib import Path

from _common import Checks, DbtProject

c = Checks("P11")
roots = []
for n in (1, 2):
    root = Path(tempfile.mkdtemp(prefix=f"root{n}-"))
    (root / "v").mkdir()
    (root / "v" / "f.csv").write_text(f"id\n{n}\n{n}\n" if n == 2 else "id\n1\n")
    roots.append(root)
SRC = """\
sources:
  - name: vendor
    tables:
      - name: feed
        config:
          meta:
            external_location: "read_csv('{{ env_var('DH_DROPS_ROOT') }}/v/*.csv', all_varchar=true)"
      - name: feed_var
        config:
          meta:
            external_location: "read_csv('{{ var('drops_root') }}/v/*.csv', all_varchar=true)"
"""
p = DbtProject({"models/src.yml": SRC, "models/m.sql": "select count(*) as n from {{ source('vendor', 'feed') }}",
                "models/mv.sql": "select count(*) as n from {{ source('vendor', 'feed_var') }}"},
               vars_=f"vars:\n  drops_root: \"{roots[0]}\"")
d1 = p.dbt("run", env={"DH_DROPS_ROOT": str(roots[0])})
n1 = p.query("select (select n from m), (select n from mv)") if d1.returncode == 0 else d1.stdout[-600:]
d2 = p.dbt("run", "--vars", f"{{drops_root: '{roots[1]}'}}", env={"DH_DROPS_ROOT": str(roots[1])})
n2 = p.query("select (select n from m), (select n from mv)") if d2.returncode == 0 else d2.stdout[-600:]
c.check(n1 == [(1, 1)], f"root 1: env_var and var sources read {n1}")
c.check(n2 == [(2, 2)], f"root 2 (same project, partial parse on): {n2}")
p.cleanup()
JINJA = """\
sources:
  - name: vendor
    tables:
      - name: feed
        config:
          meta:
            external_location: "read_csv('{{ var('drops_glob') }}', all_varchar=true)"
"""
p = DbtProject({"models/src.yml": JINJA, "models/m.sql": "select count(*) as n from {{ source('vendor', 'feed') }}"},
               vars_="vars:\n  drops_glob: \"{{ env_var('DH_DROPS_ROOT') }}/v/*.csv\"")
d3 = p.dbt("run", env={"DH_DROPS_ROOT": str(roots[0])})
compiled = (p.dir / "target" / "compiled" / "probe" / "models" / "m.sql")
text = compiled.read_text() if compiled.exists() else ""
c.check(d3.returncode != 0 and "env_var('DH_DROPS_ROOT')" in text,  # left as text; format_map halves the braces (P20)
        f"a variable holding Jinja is not rendered: the compiled source reads {text.strip()[:160]!r}")
p.cleanup()
c.done()
