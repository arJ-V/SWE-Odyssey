"""P24: dbt parse renders Jinja with execute false and reads Python models without running them: it runs
no model SQL, no run_query, no hook and no Python. Each would write a marker file if it ran."""
import tempfile
from pathlib import Path

from _common import Checks, DbtProject

c = Checks("P24")
mark = Path(tempfile.mkdtemp(prefix="p24-"))
files = {
    "models/sql_model.sql": f"select 1 as x from (select * from read_csv('/nonexistent')) "
                            f"{{% do run_query(\"copy (select 1) to '{mark}/run_query.csv'\") %}}",
    "models/jinja_model.sql": f"{{% if execute %}}{{% do run_query(\"copy (select 1) to '{mark}/execute.csv'\") %}}"
                              f"{{% endif %}}select 1 as x",
    "models/py_model.py": f"def model(dbt, session):\n    open('{mark}/python.txt', 'w').write('ran')\n"
                          f"    return session.sql('select 1 as x')\n",
    "macros/hooks.sql": f"{{% macro write_marker(name) %}}copy (select 1) to '{mark}/' || '{{{{ name }}}}.csv'{{% endmacro %}}",
}
p = DbtProject(files, vars_=f"on-run-start: [\"copy (select 1) to '{mark}/on_run_start.csv'\"]\n"
                            f"on-run-end: [\"copy (select 1) to '{mark}/on_run_end.csv'\"]\n"
                            f"models:\n  probe:\n    +pre-hook: \"copy (select 1) to '{mark}/pre_hook.csv'\"")
done = p.dbt("parse")
c.check(done.returncode == 0, f"dbt parse exit {done.returncode}: {done.stdout.strip().splitlines()[-1][:150] if done.stdout.strip() else done.stderr[-200:]}")
left = sorted(x.name for x in mark.iterdir())
c.check(left == [], f"markers after parse: {left or 'none'}")
c.check(not p.warehouse.exists(), f"no warehouse file opened or created by parse: {p.warehouse.exists()}")
manifest = (p.dir / "target" / "manifest.json").read_text()
c.check('"language": "python"' in manifest, "the Python model is in the manifest with language python")
done = p.dbt("run", "--select", "jinja_model")
c.check((mark / "execute.csv").exists(), "control: the same project run executes run_query (marker written)")
p.cleanup()
c.done()
