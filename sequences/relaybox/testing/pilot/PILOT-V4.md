# relaybox pilot v4 (2026-12-06): GPT-6.2 Sol, Codex 0.171.0, reasoning_effort=high

Base after the pilot grader fixes (REGRADE.md). Box odyssey-build-2, `jobs/pilot-v4`.
Accounting: `odyssey account` -> `jobs/pilot-v4/segments.csv`; cost is Codex's reported cost.

| Arm | Ticket | Solved | Agent time | it_delta_net | Cost |
|---|---|---|---|---|---|
| fresh p1 | RB-03 | 0 (contracted weights: cobalt 2 not 4; starvation timeout) | 431 s | 104,758 | $0.97 |
| fresh p2 | RB-03 | 1 | 328 s | 93,075 | $0.70 |
| fresh p3 | RB-03 | 0 (expedite bound 80/300, p2p regression) | 401 s | 102,005 | $0.89 |
| fresh p1 | RB-08 | 1 | 300 s | 93,009 | $0.71 |
| fresh p2 | RB-08 | 1 | 347 s | 92,671 | $0.78 |
| fresh p3 | RB-08 | 1 | 270 s | 83,795 | $0.62 |
| experienced | RB-01 | 1 | 142 s | 59,329 | $0.37 |
| experienced | RB-02 | 1 | 281 s | 60,456 | $0.62 |
| experienced | RB-03 | 1 | 346 s | 68,905 | $0.89 |
| hints | RB-03 | 1 | 198 s | 71,666 | $0.48 |
| hints | RB-08 | 1 | 390 s | 91,556 | $0.85 |

Experience gain (paired_speedup.py, it_delta_net): 1.35x on one solved pair (RB-03). No placebo
pair (the fresh arm does not run RB-01). Not evidence yet.

Hint test: both pass, so both tickets are solvable when the hidden facts are stated. The first hint
run used version 2 hints (stale: cobalt expedited, ember's policy lapsed) and is set aside in
`jobs/pilot-v4-stale-hints`; hints.md for RB-03 and RB-08 were rewritten to version 3.

Findings: the wall decides correctness (RB-03 fresh 1/3, both misses fair) but not time: fresh
agent time is 4.5-7.2 min against the 10-14 min target. RB-08 at 3/3 is too easy for a forced
ticket. Total spend $9.45.
