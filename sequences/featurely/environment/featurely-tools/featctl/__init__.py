# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""featctl, featurely's command-line tool.

The tool and the store are separate (ADR 0001, docs/architecture.md, "The tool and the store"):

- the tool is the platform team's release, installed at /opt/featurely-tools (bin/featctl, this
  package and gate/), plus featurely/stream/api.py, the handler API, which ships in each repository;
  a repository's bin/featctl runs the installed release on it;
- it never imports the store's code. Each entry point of the store runs in a child process
  (child.py), whose result the tool reads; deploy's refusals, restatements, rebuilds and key-format
  migrations and the gate's verdicts are the tool's own decisions, from files it hashes and the
  online store it reads with its own client.
"""

VERSION = "5.0.2"
