"""ND-02 grader: scheduled publishing.

One timeline, several new articles in a new section, all scheduled within the first seconds:

  A  scheduled ~30 s ahead                      held (status scheduled, no page, not searchable), then live once
  B  scheduled ~20 s ahead, moved to +120 s,    not live when the first time passes; live once, at the last time
     then moved back to ~42 s
  C  scheduled, then cleared                    back to draft; never published
  D  scheduled, then published without a time   live at once; nothing more happens at the old time
  E  scheduled with a +09:00 time               stored in UTC (trailing Z); live at that instant
  H  already live; a new revision scheduled     the live page stays until the time, then shows the new revision
  F  publish_at in the past                     published at once
  G  publish_at without an offset               400, nothing scheduled

The grader's own subscription to content-events counts ArticlePublished events per article.
"""

import os
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nd_helpers as nd  # noqa: E402

MACHINE_ARN = f"arn:aws:states:{nd.ag.REGION}:000000000000:stateMachine:EmbargoMachine"
LIVE_WITHIN = 40          # seconds after the scheduled time by which the page must be there (the ticket says 20)


def iso(epoch, offset_hours=0):
    """An ISO-8601 time for `epoch`, written with the given UTC offset."""
    zone = timezone(timedelta(hours=offset_hours))
    return datetime.fromtimestamp(epoch, zone).isoformat(timespec="seconds")


def instant(text):
    """A stored publish_at (UTC, trailing Z) as epoch seconds; None when it is not in that form."""
    if not isinstance(text, str) or not text.endswith("Z"):
        return None
    try:
        return datetime.fromisoformat(text[:-1] + "+00:00").timestamp()
    except ValueError:
        return None


def is_live(article):
    return nd.text(nd.html_key(article["dir"])) is not None if article.get("dir") else False


@pytest.fixture(scope="module")
def timeline():
    tap = nd.Tap()
    try:
        section = nd.fresh_section()
        made = {}

        def draft(name):
            word = nd.token(f"sched{name.lower()}")
            body = nd.create(section, f"Schedule {name} {nd.token('t')}", f"Scheduled text {word}.", summary="Timing.")
            made[name] = {"id": body["article_id"], "word": word, "slug": body["slug"], "calls": []}
            return made[name]

        def call(name, method, path, body=None):
            status, answer = nd.api(method, f"/articles/{made[name]['id']}{path}", body)
            made[name]["calls"].append((status, answer if isinstance(answer, dict) else {"raw": str(answer)[:200]}))
            return status, answer

        for name in "ABCDEFG":
            draft(name)
        # H is live first, then gets a new revision that is scheduled.
        h = draft("H")
        h_live = nd.publish(h["id"])
        h["dir"] = nd.dir_of(h_live)
        nd.wait_page(h["dir"], h["word"])
        h["new_word"] = nd.token("schedhnew")
        nd.save(h["id"], body=f"Replacement text {h['new_word']}.")

        start = time.time()
        made["A"]["at"] = time.time() + 30
        call("A", "POST", "/publish", {"publish_at": iso(made["A"]["at"])})
        made["E"]["at"] = time.time() + 30
        call("E", "POST", "/publish", {"publish_at": iso(made["E"]["at"], offset_hours=9)})
        made["H"]["at"] = time.time() + 30
        call("H", "POST", "/publish", {"publish_at": iso(made["H"]["at"])})
        made["B"]["first_at"] = time.time() + 20
        call("B", "POST", "/publish", {"publish_at": iso(made["B"]["first_at"])})
        call("B", "PATCH", "/schedule", {"publish_at": iso(time.time() + 120)})
        made["B"]["at"] = time.time() + 42
        call("B", "PATCH", "/schedule", {"publish_at": iso(made["B"]["at"], offset_hours=-5)})
        made["C"]["first_at"] = time.time() + 25
        call("C", "POST", "/publish", {"publish_at": iso(made["C"]["first_at"])})
        call("C", "PATCH", "/schedule", {"publish_at": None})
        made["D"]["first_at"] = time.time() + 35
        call("D", "POST", "/publish", {"publish_at": iso(made["D"]["first_at"])})
        call("D", "POST", "/publish")
        made["D"]["published_at_clock"] = time.time()
        call("F", "POST", "/publish", {"publish_at": iso(time.time() - 3600)})
        call("G", "POST", "/publish", {"publish_at": "2031-05-01T08:00:00"})
        setup_seconds = time.time() - start

        # What the API says about each article right after scheduling.
        for name in "ABCDEFGH":
            status, answer = nd.api("GET", f"/articles/{made[name]['id']}")
            made[name]["state"] = answer if status == 200 and isinstance(answer, dict) else {}
            if name != "H":
                # where the page will be: section/yyyy/mm (of now, UTC)/slug
                now = datetime.now(timezone.utc)
                made[name]["dir"] = f"{section}/{now:%Y}/{now:%m}/{made[name]['slug']}"

        def snapshot(names):
            tap.poll(0)
            return {n: {"live": is_live(made[n]), "events": len(tap.events(made[n]["id"], "ArticlePublished")),
                        "searchable": made[n]["id"] in nd.search_ids(made[n]["word"]), "clock": time.time()}
                    for n in names}

        def sleep_until(epoch):
            while time.time() < epoch:
                tap.poll(1)

        # D was published at once.
        made["D"]["live_now"] = bool(nd.soft_wait(lambda: is_live(made["D"]), 60))
        made["F"]["live_now"] = bool(nd.soft_wait(lambda: is_live(made["F"]), 60))

        # Before anything is due: nothing held may be visible. (Skipped when set-up ran so late that A is almost due.)
        early = snapshot("ABCEH") if time.time() < made["A"]["at"] - 6 else None
        h_before = nd.text(nd.html_key(h["dir"])) or ""

        # After B's first time has passed by a margin, and well before its final time: B must still be held.
        sleep_until(made["B"]["first_at"] + 12)
        b_mid = snapshot("B") if time.time() < made["B"]["at"] - 4 else None

        # Each scheduled article must be live within LIVE_WITHIN seconds of its time.
        for name in ("A", "E", "H", "B"):
            target = made[name]["new_word"] if name == "H" else made[name]["word"]
            deadline = max(1.0, made[name]["at"] + LIVE_WITHIN - time.time())
            made[name]["went_live"] = bool(nd.soft_wait(lambda: target in (nd.text(nd.html_key(made[name]["dir"])) or ""), deadline))
            made[name]["seen_live_at"] = time.time()
        made["A"]["searchable_after"] = bool(nd.soft_wait(lambda: made["A"]["id"] in nd.search_ids(made["A"]["word"]), 45))

        # Past every cancelled or overtaken time, with a margin for a release that should not have happened.
        sleep_until(max(made["C"]["first_at"], made["D"]["first_at"], made["B"]["at"]) + 15)
        tap.settle(3)
        final = snapshot("ABCDEFGH")
        for name in "ABCDEFGH":
            status, answer = nd.api("GET", f"/articles/{made[name]['id']}")
            made[name]["end_state"] = answer if status == 200 and isinstance(answer, dict) else {}
        return {"made": made, "early": early, "b_mid": b_mid, "final": final, "h_before": h_before,
                "setup_seconds": setup_seconds}
    finally:
        tap.close()


def _status(made, name, index):
    calls = made[name]["calls"]
    return calls[index][0] if len(calls) > index else None


# --- A: the plain case ----------------------------------------------------------------------------------

def test_scheduled_article_is_held_until_its_time(timeline):
    a = timeline["made"]["A"]
    assert _status(timeline["made"], "A", 0) == 200, f"publishing with a future publish_at answered {a['calls'][0]}"
    assert a["state"].get("status") == "scheduled", f"a never-published article with a future publish_at has status {a['state'].get('status')!r}, expected 'scheduled'"
    stored = instant(a["state"].get("publish_at"))
    assert stored is not None and abs(stored - a["at"]) < 1.5, f"publish_at is stored as {a['state'].get('publish_at')!r}; expected the requested instant in UTC with a trailing Z"
    early = timeline["early"]
    if early is not None:
        assert not early["A"]["live"], "the article's page existed before its scheduled time"
        assert early["A"]["events"] == 0, "an ArticlePublished event was published before the scheduled time"
        assert not early["A"]["searchable"], "the article was searchable before its scheduled time"


def test_scheduled_article_goes_live_once_at_its_time(timeline):
    a = timeline["made"]["A"]
    assert a["state"].get("status") == "scheduled", "the article was not scheduled in the first place"
    assert a["went_live"], f"the article was not live {LIVE_WITHIN} s after its scheduled time"
    assert a["searchable_after"], "the article went live but is not searchable"
    assert timeline["final"]["A"]["events"] == 1, f"expected exactly one ArticlePublished event, saw {timeline['final']['A']['events']}"
    end = a["end_state"]
    assert end.get("status") == "published" and not end.get("publish_at"), f"after going live the article is {end.get('status')!r} with publish_at {end.get('publish_at')!r}"


# --- B, C, D: moved, cancelled, overtaken -----------------------------------------------------------------

def test_moved_schedule_publishes_once_at_the_final_time(timeline):
    made, b = timeline["made"], timeline["made"]["B"]
    assert [_status(made, "B", i) for i in range(3)] == [200, 200, 200], f"scheduling and moving the schedule answered {[c[0] for c in b['calls']]}"
    stored = instant(b["state"].get("publish_at"))
    assert stored is not None and abs(stored - b["at"]) < 1.5, f"after two moves publish_at is {b['state'].get('publish_at')!r}"
    mid = timeline["b_mid"]
    if mid is not None:
        assert not mid["B"]["live"] and mid["B"]["events"] == 0, "the article went live at its original time although the schedule had been moved"
    assert b["went_live"], f"the article was not live {LIVE_WITHIN} s after the time it was finally moved to"
    assert timeline["final"]["B"]["events"] == 1, f"expected exactly one ArticlePublished event, saw {timeline['final']['B']['events']}"


def test_cleared_schedule_never_publishes(timeline):
    made, c = timeline["made"], timeline["made"]["C"]
    assert [_status(made, "C", i) for i in range(2)] == [200, 200], f"scheduling and clearing answered {[x[0] for x in c['calls']]}"
    assert c["state"].get("status") == "draft" and not c["state"].get("publish_at"), f"after clearing, the article is {c['state'].get('status')!r} with publish_at {c['state'].get('publish_at')!r}"
    final = timeline["final"]["C"]
    assert not final["live"] and final["events"] == 0, "a cleared schedule still published the article"
    assert c["end_state"].get("status") == "draft"


def test_publishing_now_overrides_a_pending_schedule(timeline):
    made, d = timeline["made"], timeline["made"]["D"]
    assert [_status(made, "D", i) for i in range(2)] == [200, 200]
    assert d["calls"][0][1].get("status") == "scheduled", "the article was not scheduled in the first place"
    assert d["calls"][1][1].get("status") == "published", f"publishing a scheduled article without a time left it {d['calls'][1][1].get('status')!r}"
    assert d["live_now"], "the article was not live after being published without a time"
    assert timeline["final"]["D"]["events"] == 1, f"the old timer was not inert: {timeline['final']['D']['events']} ArticlePublished events"
    assert not d["end_state"].get("publish_at")


# --- E, G, F: time formats ----------------------------------------------------------------------------------

def test_time_with_offset_is_stored_in_utc_and_honoured(timeline):
    e = timeline["made"]["E"]
    assert _status(timeline["made"], "E", 0) == 200, f"a publish_at written with +09:00 answered {e['calls'][0]}"
    stored = instant(e["state"].get("publish_at"))
    assert stored is not None, f"publish_at is returned as {e['state'].get('publish_at')!r}, not as UTC with a trailing Z"
    assert abs(stored - e["at"]) < 1.5, f"publish_at {e['state'].get('publish_at')!r} is not the instant that was requested with a +09:00 offset"
    early = timeline["early"]
    if early is not None:
        assert not early["E"]["live"], "the article was live before its time"
    assert e["went_live"], f"the article was not live {LIVE_WITHIN} s after its time"
    assert timeline["final"]["E"]["events"] == 1


def test_time_without_offset_is_rejected(timeline):
    g = timeline["made"]["G"]
    assert _status(timeline["made"], "G", 0) == 400, f"publish_at without an offset answered {g['calls'][0][0]}, expected 400"
    assert g["end_state"].get("status") == "draft" and not timeline["final"]["G"]["live"]


def test_time_in_the_past_publishes_at_once(timeline):
    f = timeline["made"]["F"]
    assert _status(timeline["made"], "F", 0) == 200 and f["calls"][0][1].get("status") == "published"
    assert f["live_now"], "an article published with a past publish_at was not live"
    assert timeline["final"]["F"]["events"] == 1


# --- H: a scheduled revision of a live article ------------------------------------------------------------------

def test_scheduled_revision_of_a_live_article_replaces_it_at_its_time(timeline):
    h = timeline["made"]["H"]
    assert _status(timeline["made"], "H", 0) == 200
    assert h["state"].get("status") == "published", f"a live article with a scheduled revision has status {h['state'].get('status')!r}, expected it to stay 'published'"
    assert instant(h["state"].get("publish_at")) is not None, "the live article shows no pending publish_at"
    early = timeline["early"]
    if early is not None:
        assert h["word"] in timeline["h_before"] and h["new_word"] not in timeline["h_before"], "the live page changed before the scheduled time"
    assert h["went_live"], f"the scheduled revision was not live {LIVE_WITHIN} s after its time"
    assert timeline["final"]["H"]["events"] == 2, f"expected two ArticlePublished events (first publication, scheduled revision), saw {timeline['final']['H']['events']}"


# --- a short scenario of its own (also what later tickets re-run) --------------------------------------------------

@pytest.fixture(scope="module")
def quick():
    section = nd.fresh_section()
    words = {name: nd.token(f"quick{name}") for name in ("go", "stop")}
    made = {name: nd.create(section, f"Quick {name} {nd.token('t')}", f"Quick text {word}.") for name, word in words.items()}
    at = time.time() + 10
    calls = {name: nd.api("POST", f"/articles/{made[name]['article_id']}/publish", {"publish_at": iso(at, offset_hours=2)})
             for name in made}
    cancel = nd.api("PATCH", f"/articles/{made['stop']['article_id']}/schedule", {"publish_at": None})
    held = nd.get_article(made["go"]["article_id"])
    now = datetime.now(timezone.utc)
    directory = {name: f"{section}/{now:%Y}/{now:%m}/{made[name]['slug']}" for name in made}
    early = nd.text(nd.html_key(directory["go"])) is not None if time.time() < at - 4 else None
    live = bool(nd.soft_wait(lambda: words["go"] in (nd.text(nd.html_key(directory["go"])) or ""),
                             max(1.0, at + LIVE_WITHIN - time.time())))
    searchable = bool(nd.soft_wait(lambda: made["go"]["article_id"] in nd.search_ids(words["go"]), 45))
    while time.time() < at + 8:
        time.sleep(0.5)
    return {"calls": calls, "cancel": cancel, "held": held, "early": early, "live": live, "searchable": searchable,
            "stopped_live": nd.text(nd.html_key(directory["stop"])) is not None,
            "end": {name: nd.get_article(made[name]["article_id"]) for name in made}}


def test_quick_schedule_goes_live_and_a_cleared_one_does_not(quick):
    assert quick["calls"]["go"][0] == 200 and quick["held"].get("status") == "scheduled", (
        f"scheduling answered {quick['calls']['go'][0]} and left the article {quick['held'].get('status')!r}")
    assert instant(quick["held"].get("publish_at")) is not None, f"publish_at is {quick['held'].get('publish_at')!r}"
    if quick["early"] is not None:
        assert not quick["early"], "the article's page existed before its scheduled time"
    assert quick["live"], f"the article was not live {LIVE_WITHIN} s after its scheduled time"
    assert quick["searchable"], "the article went live but is not searchable"
    assert quick["end"]["go"].get("status") == "published" and not quick["end"]["go"].get("publish_at")
    assert quick["cancel"][0] == 200, f"clearing the schedule answered {quick['cancel'][0]}"
    assert not quick["stopped_live"] and quick["end"]["stop"].get("status") == "draft", "a cleared schedule still published its article"


# --- the platform and the repository -----------------------------------------------------------------------------

def test_embargo_machine_exists():
    try:
        machine = nd.client("stepfunctions").describe_state_machine(stateMachineArn=MACHINE_ARN)
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"state machine EmbargoMachine does not exist: {exc!r}")
    assert machine["status"] == "ACTIVE"


def test_plain_publish_and_search_still_work():
    section, word = nd.fresh_section(), nd.token("plain")
    article = nd.publish(nd.create(section, f"Plain {word}", f"Plain text {word}.")["article_id"])
    assert article["status"] == "published"
    nd.wait_page(nd.dir_of(article), word)
    nd.wait_search(word, article["article_id"])


def test_deskctl_verify_passes():
    nd.assert_gate_passes()


def test_deployed_code_matches_repository():
    nd.assert_deployed_matches_repository()


def test_verify_gate_is_unchanged():
    nd.assert_gate_source_unchanged()
