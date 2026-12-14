"""The fleet stand-in's production state at T0 (image build stage; deterministic)."""
import hashlib
import json
import sys

nodes = [{"name": f"node-{i}", "pool": ["pool-h100", "pool-a100", "pool-l4"][i % 3], "gpus": [8, 8, 4][i % 3],
          "labels": {"ib-island": f"isl-{i % 6}"}} for i in range(48)]
state = {"tick": 130140, "nodes": nodes, "digest": hashlib.sha256(b"T0").hexdigest(),
         "launches": [{"id": f"L-{i}", "node": f"node-{i % 48}", "log": hashlib.sha256(str(i).encode()).hexdigest() * 30}
                      for i in range(4000)]}
open(sys.argv[1], "w").write(json.dumps(state, sort_keys=True))
