"""One module per streaming feature version: <name>_v<k>.py (ADR 0007). Each imports only
featurely.stream.api, defines SOURCES and handle(event), and is part of its version's published
definition (its hash is in registry/registry.lock)."""
