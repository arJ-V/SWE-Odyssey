# 2026-04-08: disk full from a forgotten rehearsal slot

**What happened.** A rehearsal clone created for a release in March was never dropped. Its slot
kept WAL for the whole cluster from that day; three weeks later the dev cluster's disk filled and
the dev source stopped accepting writes.

**Fixes.** At most three live rehearsals; `cdcctl rehearse drop` and `rehearse gc`; `cdcctl lag`
lists every slot.
