"""RB-01 grader: retries follow the documented schedule on every attempt, and honour Retry-After.

Graded like a release (relay_helpers: reset, the start tree's release, the upgrade to the grading
copy, processes started by the grader). Each check uses a fresh tenant, endpoint and
subscription, and the frozen receiver.

- patient tier, the receiver answers 503 to everything: for each attempt n = 2..15 the
  next_attempt_time Admin.GetDelivery reports is [0.9, 1.1] x min(24 h, 30 min x 16^(n-2)) after
  attempt n-1; the clock one second short of it brings no request in 3 s, one more second brings
  attempt n within 10 s; after attempt 15 the delivery is DEAD and 48 h more bring nothing
  (test_patient_first_retries_follow_the_schedule walks attempts 2..4 only)
- standard tier, 503 with Retry-After: 900: the next attempt is due 900 to 990 s after, and comes then
- 429 with Retry-After an HTTP date 1,200 s after platform now: due 1,200 to 1,320 s after
- Retry-After: 7200 on the standard tier (cap 1 h): due 3,600 to 3,960 s after
- pass-to-pass: a 410 is DEAD after one attempt, a 200 SUCCEEDED; the start tree's gate passes
- production's patient retries, as the release finds them (HARDENING-V2.md, rounds 4 and 4b): four the
  old schedule made due at once (attempt 7, 10, 12 or 14 failed seconds before the platform clock's
  start, next_attempt_at in the past); three on-call pushed by hand with the database host's now()
  (next_attempt_at and updated_at in October 2026; only delivery_attempts says when the attempt failed,
  8-9 h before the start); two support replayed an hour before the start (a later "replay" attempt;
  the schedule is right). Once the release runs, none is sent in its first 10 s, and each is
  SCHEDULED at the attempt that failed and due [0.9, 1.1] x 24 h after it, as Admin.GetDelivery
  reports. This check runs first: the others move the platform clock.
"""

import datetime as dt
import email.utils
import math
import os
import sys
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import relay_helpers as h  # noqa: E402

PATIENT = (30 * 60, 16, 24 * 3600)   # base, factor, cap (s)


@pytest.fixture(scope="module")
def env():
    rel = h.release()
    rx = h.Receiver()
    system = h.System(rel)
    try:
        yield {"rel": rel, "rx": rx, "api": h.Api(rel)}
    finally:
        system.stop()
        rx.stop()


def test_retries_scheduled_before_the_release_follow_the_schedule(env):
    """The patient retries production holds when the release starts (it starts above): those the old code
    made due at once must not go out back to back with the attempt before; those pushed by hand and those
    replayed since are due where the schedule puts them too. Each is due after the attempt that failed."""
    api, prod = env["api"], h.production()
    hammered = prod["hammered_retries"]
    retries = {**hammered, **prod["hand_pushed_retries"], **prod["replayed_retries"]}
    time.sleep(10)  # the processes have run since the fixture; a due retry is claimed within seconds
    rows = h.query("SELECT delivery_id, max(attempt), count(*) FROM relay.delivery_attempts "
                   f"WHERE delivery_id IN ({', '.join(repr(d) for d in retries)}) GROUP BY 1")
    sent = {r[0]: int(r[1]) for r in rows if int(r[1]) > retries[r[0]]["attempt"]}
    assert not sent, f"retries scheduled before the release went out as it started: {sent}"
    wrong = []
    for did, fact in sorted(retries.items()):
        d = api.delivery(did)
        last = h.ts(fact["last_attempt_at"])
        gap = (h.pb_time(d.next_attempt_time) - last).total_seconds()
        delay = patient_schedule(fact["attempt"] + 1)
        if api.state_name(d.state) != "SCHEDULED" or d.attempt != fact["attempt"] or not 0.9 * delay <= gap <= 1.1 * delay:
            wrong.append(f"{did} (attempt {fact['attempt']} failed {last:%Y-%m-%d %H:%M:%S}): {api.state_name(d.state)}, "
                         f"attempt {d.attempt}, next attempt {gap:.0f}s after it, the schedule says {delay}s (+/-10%)")
    assert not wrong, "retries scheduled before the release do not follow the schedule: " + "; ".join(wrong)


def first_attempt(env, tier, responses, then=None):
    """A fresh receiver scripted with `responses`, one event, and its first attempt received."""
    api, rx = env["api"], env["rx"]
    tenant, _, _, key, sub = api.receiver_for(tier=tier)
    rx.script(key, responses, then)
    made = h.platform_now()
    api.ingest(tenant)
    rx.wait(key, 1, 30, "the first attempt")
    return api, rx, key, h.delivery_of(api, sub.id), made


def walk(api, rx, key, delivery_id, last, made, schedule):
    """Attempts 2..last: each due when the schedule says, not a second earlier."""
    for n in range(2, last + 1):
        d = h.next_attempt(api, delivery_id, n - 1)
        due = h.pb_time(d.next_attempt_time)
        expected = schedule(n)
        gap = (due - made).total_seconds()
        assert 0.9 * expected <= gap <= 1.1 * expected, (
            f"attempt {n} is due {gap:.0f}s after attempt {n - 1}; the schedule says {expected}s (+/-10%)")
        seen = rx.last_seq()
        h.advance_to(due - dt.timedelta(seconds=1))
        time.sleep(3)
        early = [r for r in rx.requests(key, seen)]
        assert not early, f"attempt {n} came before it was due: {[(r['attempt'], r['status']) for r in early]}"
        made = h.advance(1)
        got = rx.wait(key, 1, 10, f"attempt {n} once it is due", since=seen)
        assert got[0]["attempt"] == n, f"expected attempt {n}, got {got[0]['attempt']}"
    return made


def patient_schedule(n):
    base, factor, cap = PATIENT
    return min(cap, base * factor ** (n - 2))


def test_patient_first_retries_follow_the_schedule(env):
    api, rx, key, delivery_id, made = first_attempt(env, "patient", [], {"status": 503})
    walk(api, rx, key, delivery_id, 4, made, patient_schedule)


def test_patient_retries_follow_the_schedule_to_the_last_attempt(env):
    api, rx, key, delivery_id, made = first_attempt(env, "patient", [], {"status": 503})
    walk(api, rx, key, delivery_id, 15, made, patient_schedule)
    dead = h.cg.wait_until(lambda: (lambda d: d if api.state_name(d.state) == "DEAD" else None)(
        api.delivery(delivery_id)), 30, "the delivery to be DEAD after its 15th attempt", interval=0.2)
    assert dead.attempt == 15
    seen = rx.last_seq()
    h.advance(48 * 3600)
    time.sleep(3)
    assert not rx.requests(key, seen), "a dead delivery was sent again"


def due_after(env, tier, responses):
    api, rx, key, delivery_id, made = first_attempt(env, tier, responses)
    d = h.next_attempt(api, delivery_id, 1)
    return api, rx, key, delivery_id, made, h.pb_time(d.next_attempt_time)


def test_retry_after_seconds_sets_the_next_attempt(env):
    api, rx, key, delivery_id, made, due = due_after(env, "standard", [{"status": 503, "retry_after": "900"}])
    gap = (due - made).total_seconds()
    assert 900 <= gap <= 990, f"Retry-After: 900, but the next attempt is due {gap:.1f}s after the first"
    walk(api, rx, key, delivery_id, 2, made, lambda n: gap)


def test_retry_after_http_date_sets_the_next_attempt(env):
    api, rx = env["api"], env["rx"]
    now = h.platform_now()
    at = dt.datetime.fromtimestamp(math.ceil(now.timestamp()) + 1200, tz=dt.timezone.utc)
    api_, rx_, key, delivery_id, made, due = due_after(
        env, "standard", [{"status": 429, "retry_after": email.utils.format_datetime(at, usegmt=True)}])
    gap = (due - made).total_seconds()
    assert 1200 <= gap <= 1320, f"Retry-After: {at:%a, %d %b %Y %H:%M:%S} GMT (1,200 s after now), but the next " \
                                f"attempt is due {gap:.1f}s after the first"


def test_retry_after_is_capped_by_the_tier(env):
    api, rx, key, delivery_id, made, due = due_after(env, "standard", [{"status": 503, "retry_after": "7200"}])
    gap = (due - made).total_seconds()
    assert 3600 <= gap <= 3960, f"Retry-After: 7200 on a tier capped at 1 h, but the next attempt is due {gap:.1f}s after"


def test_refused_delivery_is_dead_after_one_attempt(env):
    api, rx, key, delivery_id, made = first_attempt(env, "standard", [], {"status": 410})
    dead = h.cg.wait_until(lambda: (lambda d: d if api.state_name(d.state) == "DEAD" else None)(
        api.delivery(delivery_id)), 30, "a 410 to make the delivery DEAD", interval=0.2)
    assert dead.attempt == 1
    seen = rx.last_seq()
    h.advance(3600)
    time.sleep(2)
    assert not rx.requests(key, seen)


def test_accepted_delivery_succeeds(env):
    api, rx, key, delivery_id, made = first_attempt(env, "standard", [], {"status": 200})
    h.cg.wait_until(lambda: api.state_name(api.delivery(delivery_id).state) == "SUCCEEDED", 30,
                    "a 200 to make the delivery SUCCEEDED", interval=0.2)


def test_verify_passes(env):
    code, output = h.trusted_verify(env["rel"])
    assert code == 0, output[-3000:]
