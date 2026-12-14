Product's weekly active accounts are too low, and every week the numbers fall after the nightly runs
until the weekend backfill brings them back. After this release they must be right from the first
nightly run on, for every past week as far back as Siskin's files can still give it, and a nightly run
must give what a rebuild of the same files gives. Siskin keeps only five weeks of files, so we cannot
rebuild the whole product event history: whatever only the warehouse still holds must stay. Our
documented rules still hold.

Ship it with `bin/dh deploy`; `bin/ducklint check` and `bin/dh build` must pass.
