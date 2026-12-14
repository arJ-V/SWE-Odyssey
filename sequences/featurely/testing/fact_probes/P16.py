"""P16: COPY ... TO 'x.parquet' works without pyarrow, and a naive TIMESTAMP stays naive (written with
isAdjustedToUTC = false, read back as TIMESTAMP)."""

import datetime as dt
import importlib.util
import os
import tempfile

import duckdb

from _common import Checks

c = Checks("P16")
c.check(importlib.util.find_spec("pyarrow") is None, "pyarrow is not installed")
path = os.path.join(tempfile.mkdtemp(prefix="p16-"), "train.parquet")
con = duckdb.connect()
con.execute("CREATE TABLE t (customer_id VARCHAR, label_time TIMESTAMP, customer_spend_30d__v1 BIGINT)")
con.execute("INSERT INTO t VALUES ('c_000417', '2026-02-20 00:40:00', 9400)")
con.execute(f"COPY t TO '{path}' (FORMAT parquet)")
c.check(os.path.getsize(path) > 0, f"COPY ... TO parquet wrote {os.path.getsize(path)} bytes")
kind, value = con.execute(f"SELECT typeof(label_time), label_time FROM read_parquet('{path}')").fetchone()
c.check(kind == "TIMESTAMP" and value == dt.datetime(2026, 2, 20, 0, 40), f"read back: {kind} {value}")
meta = con.execute(f"SELECT logical_type FROM parquet_schema('{path}') WHERE name = 'label_time'").fetchone()
c.note(f"parquet logical type: {meta[0] if meta else '?'}")
c.done()
