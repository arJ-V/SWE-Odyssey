"""P8: read_json(..., format='newline_delimited', columns={...}) reads batch files with explicit types,
offline (the JSON extension is in the wheel), one file or a list of files with their file names."""

import json
import os
import tempfile

import duckdb

from _common import Checks

COLUMNS = {"event_id": "VARCHAR", "type": "VARCHAR", "customer_id": "VARCHAR", "zone_id": "VARCHAR",
           "order_id": "VARCHAR", "time_ms": "BIGINT", "order_time_ms": "BIGINT", "amount_minor": "BIGINT",
           "reason": "VARCHAR"}
c = Checks("P8")
directory = tempfile.mkdtemp(prefix="p8-")
events = [
    {"event_id": "e1", "type": "order_placed", "customer_id": "c_000417:2", "zone_id": "z_harbor_01",
     "order_id": "o1", "time_ms": 1772416800000, "amount_minor": 4150, "items": 3},
    {"event_id": "e2", "type": "order_cancelled", "customer_id": "c_000417:2", "zone_id": "z_harbor_01",
     "order_id": "o1", "time_ms": 1772420400000, "order_time_ms": 1772416800000, "amount_minor": 4150},
]
paths = []
for name, rows in (("b-0001", events), ("b-0002", events[:1])):
    path = os.path.join(directory, f"{name}.jsonl")
    with open(path, "w", encoding="utf-8") as out:
        out.writelines(json.dumps(e) + "\n" for e in rows)
    paths.append(path)
con = duckdb.connect()
columns = "{" + ", ".join(f"'{k}': '{v}'" for k, v in COLUMNS.items()) + "}"
rel = con.execute(f"SELECT * FROM read_json(?, format = 'newline_delimited', columns = {columns})", [paths[0]])
names = [d[0] for d in rel.description]
rows = rel.fetchall()
c.check(names == list(COLUMNS), f"columns as given: {names}")
c.check(rows[0][5] == 1772416800000 and rows[1][6] == 1772416800000 and rows[0][6] is None,
        f"typed values, a missing key is NULL: time_ms={rows[0][5]}, order_time_ms={rows[0][6]}/{rows[1][6]}")
types = con.execute(f"SELECT typeof(time_ms), typeof(customer_id) FROM read_json(?, format = 'newline_delimited', "
                    f"columns = {columns}) LIMIT 1", [paths[0]]).fetchone()
c.check(types == ("BIGINT", "VARCHAR"), f"types {types}")
rows = con.execute(f"SELECT filename, count(*) FROM read_json(?, format = 'newline_delimited', columns = {columns}, "
                   f"filename = true) GROUP BY 1 ORDER BY 1", [paths]).fetchall()
c.check([(os.path.basename(f), n) for f, n in rows] == [("b-0001.jsonl", 2), ("b-0002.jsonl", 1)],
        f"a list of files with filename = true: {[(os.path.basename(f), n) for f, n in rows]}")
loaded = con.execute("SELECT extension_name, loaded, install_mode FROM duckdb_extensions() "
                     "WHERE extension_name IN ('json', 'parquet', 'icu') ORDER BY 1").fetchall()
c.note(f"extensions: {loaded}")
c.done()
