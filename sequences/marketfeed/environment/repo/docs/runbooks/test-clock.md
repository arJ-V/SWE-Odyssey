# Runbook: the test clock

```sh
bin/feedctl clock show
bin/feedctl clock advance 3600      # the system now believes it is an hour later
bin/feedctl clock reset
```

The offset lives in the `clock` item of the `settings` table and is picked up by every function
within a second (`adr/0008-system-clock.md`). It only changes what the code is told the time is.
Nothing is triggered by moving it: the every-minute rule fires on real minutes and queue delays
count real seconds. To see what the scheduled function does at the new time, invoke it:

```sh
aws lambda invoke --function-name mf-tick /tmp/tick.json && cat /tmp/tick.json
```

Reset the clock when you are done. Rows written while the clock was ahead keep their timestamps.
