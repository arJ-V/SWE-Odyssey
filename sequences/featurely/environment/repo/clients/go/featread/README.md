# featread (Go)

Direct reads of featurely's online store for Risk's order service (ADR 0013). Standard library only.

| Package | What |
|---|---|
| `keys` | Port of `featurely/online/keys.py`: keys, fields, `DecodeKey`, slots, `KeyFormat`, glob escaping |
| `codec` | Port of `featurely/online/codec.py` |
| `catalog` | The versions a service reads: `bin/featctl registry show REF --json` documents; `registry.lock` |
| `resp` | A small RESP2 client (HMGET, GET, SCAN, pipelining) |
| `featread` | `Reader`: values at each version's slot; `Entities`, `EntityKeys`; `RedisStore`, `MapStore` |
| `vectors`, `cmd/featread-vectors` | The gate's H3-vectors answer |

```
go test ./...                                  # unit tests
bin/featctl validate --rule H3-vectors         # (repository root) this port against keys.py and the vectors
```

A change to `featurely/online/keys.py` changes `keys/` in the same commit, and `clients/ts/featread`
too: the gate says where they disagree.
