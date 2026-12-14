"""P10: in dbt build a failing test skips every node downstream; exit code 1."""
from _common import Checks, DbtProject

c = Checks("P10")
p = DbtProject({
    "models/a.sql": "select 1 as id union all select 1",
    "models/b.sql": "select * from {{ ref('a') }}",
    "models/c.sql": "select * from {{ ref('b') }}",
    "models/a.yml": "models:\n  - name: a\n    data_tests:\n      - dh_grain:\n          arguments:\n            columns: [id]\n",
    "tests/generic/dh_grain.sql": "{% test dh_grain(model, columns) %}\nselect {{ columns | join(', ') }} from {{ model }} "
                                  "group by all having count(*) > 1\n{% endtest %}\n",
})
done = p.dbt("build")
out = done.stdout
c.check(done.returncode == 1, f"exit code {done.returncode}")
c.check("SKIP relation" in out and " b " in out.replace(".", " ") and out.count("SKIP") >= 2,
        "b and c are skipped after a's test fails")
for line in out.splitlines():
    if "SKIP" in line or "FAIL" in line or "Done." in line:
        c.note(line.strip()[-150:])
p.cleanup()
c.done()
