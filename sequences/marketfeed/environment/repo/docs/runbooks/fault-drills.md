# Runbook: fault drills

Why they exist and what they do: `adr/0006-fault-drills.md`.

```sh
bin/feedctl drill start --unprocessed 0.2 --table prices --minutes 5    # 20% of batches hand items back
bin/feedctl drill start --throttle 0.3 --table price_cache              # 30% of write attempts throttled
bin/feedctl drill start --stuck SKU-00042 --table prices                # that SKU's writes never get through
bin/feedctl drill status                                                 # settings and what was injected so far
bin/feedctl drill stop
```

A drill applies to every function and tool, within about a second of being started, and ends by
itself after `--minutes` (default 10). `start` replaces the current drill and resets its
counters. Options can be combined; `--table` can be repeated, and without it the drill applies
to all tables.

A drill is live traffic shaping for the whole account: stop it when you are done, and do not
leave one running while you judge whether something unrelated works.
