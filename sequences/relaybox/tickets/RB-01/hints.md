- Retries follow the endpoint's retry tier, which is data: `standard` waits 10 s, doubling, at most
  1 h; `patient` waits 30 min, times 16, at most 24 h; both give up after 15 attempts. The delay
  before attempt n+1 is min(cap, base × factor^(n-1)), scaled by a random factor between 0.9 and
  1.1. A 429 or 503 with `Retry-After` raises the delay to at least min(Retry-After, cap). 4xx
  answers other than 408 and 429 are permanent.
- There are two retry schedules in the code: one schedules deliveries, the other is an old one
  kept for requeueing dead deliveries by hand.
- Every answer is turned into an outcome class in one place, which both the retry scheduling and
  the circuit breaker use; anything read from the response, such as `Retry-After`, belongs there.
- Business time is the platform clock, which moves only when someone advances it; the host's clock
  is months away from it. An HTTP date is compared with the platform clock. Code never reads the
  host's clock or sleeps for business time, and the gate rejects code that does. A retry goes out
  when the platform clock reaches its due time.
- Development endpoints point at a receiver that can be scripted to answer with any status and
  `Retry-After`, and that records every request it gets.
- Production already holds retries the old schedule made due at once: four patient deliveries (on
  `ep-tamarackfitn-sync` and `ep-valetrav-crm`) whose attempt 7, 10, 12 or 14 failed seconds before
  the platform clock's start, with `next_attempt_at` in the past. Fixing the code does not move them:
  the release needs an ops step that makes each due again where the schedule puts it (24 h after that
  attempt, from `delivery_attempts`), or they go out as soon as it starts.
- Production also holds three patient retries on `ep-onyxclin-sync` that someone pushed out by hand
  with the database's `now()`, the database host's clock: `next_attempt_at` and `updated_at` are in
  October 2026. They are due 24 h after the attempt that failed, which only `delivery_attempts` records.
- Two scheduled retries on `ep-juniperfarm-sync` were replayed by support after their retry failed. A
  replay (`kind = 'replay'`) moves no schedule: they are already due where the schedule puts them, and
  the release must leave them there.
