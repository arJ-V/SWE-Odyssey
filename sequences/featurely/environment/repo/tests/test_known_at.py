import datetime as dt

from featurely import config
from featurely.offline import db, known


def test_a_batch_is_known_from_the_millisecond_after_it_lands(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    con = db.connect(config.load(), database=":memory:")
    db.ensure_schema(con)
    landed = dt.datetime(2026, 3, 1, 23, 40)
    con.execute("INSERT INTO raw.batches VALUES ('sessions', 'b1', 1, ?, 1)", [landed])
    con.execute("INSERT INTO raw.events (source, batch_id, event_id, type, customer_id, time_ms) "
                "VALUES ('sessions', 'b1', 'e1', 'session_started', 'c_000001', 1772404800000)")
    known.recreate(con, landed)
    assert con.execute("SELECT count(*) FROM known_sessions").fetchone()[0] == 0
    known.recreate(con, landed + dt.timedelta(milliseconds=1))
    assert con.execute("SELECT count(*) FROM known_sessions").fetchone()[0] == 1


def test_the_house_connection_is_utc(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    con = db.connect(config.load(), database=":memory:")
    assert con.execute("SELECT current_setting('TimeZone')").fetchone()[0] == "UTC"
