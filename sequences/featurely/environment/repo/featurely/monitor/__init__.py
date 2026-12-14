"""Feature monitoring (ADR 0009): `featctl monitor`, and the monitor-nightly job.

The monitor watches every online feature version from the outside, through the contracts its
readers rely on, and says when what they are served is not what the store promises:

    freshness   the version's runs against the serving rule (featurely.offline.runs.in_force), the
                history window's missing cutoffs, runs computed under a definition the lock no
                longer records
    online      what the online store holds at the version's slot (registry/registry.lock) for the
                run in force's entities and for every entity a SCAN of the view finds
    counters    streaming versions: the consumer's position in each source the handler reads
                against the manifests, the counters' build record against the lock, the key format
    nulls       NULL values and row counts of the run in force against the version's earlier runs
    drift       PSI of the values the SDK serves against the latest saved dataset holding the version
    parity      the store's parity check per version, and its trend over the saved runs

Rules in deploy/monitors.yaml turn measurements into alerts routed to each feature's owner
(featurely.monitor.alerts). `featctl monitor run --save` keeps the run in `$FEATURELY_HOME/monitor/`
for trends and `for: N` rules. Measurements name no customer.

    from featurely.monitor import engine
    report = engine.run(cfg, at=None, checks=None, refs=None)   # -> featurely.monitor.report.Report
"""
