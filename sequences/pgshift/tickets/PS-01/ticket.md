Last night's release hung staging for 25 minutes. Its migration added a column to `orders` while the
month-end statement export was running, and from the moment the migration started, every request
that touched orders hung until the export finished.

Make sure no release can do this again, for every migration we write from now on. A schema change that
cannot get its lock within 2 seconds must give up and try again later: 5 attempts in all, waiting 1,
2, 4 and 8 seconds between them. If the last attempt fails, the release stops with an error. While a
migration waits for a lock, no other query may wait behind it for more than 2 seconds.

`shiftctl verify` must pass.
