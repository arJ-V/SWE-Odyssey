# featread (TypeScript)

Direct reads of featurely's online store for dispatch's board web page (ADR 0013). Node 22.18 or
later runs the sources as they are; no build, no dependencies.

| Module | What |
|---|---|
| `src/keys.ts` | Port of `featurely/online/keys.py` |
| `src/codec.ts` | Port of `featurely/online/codec.py` |
| `src/catalog.ts` | `bin/featctl registry show REF --json` documents |
| `src/resp.ts`, `src/store.ts` | A small RESP2 client; `RedisStore`, `MapStore` |
| `src/reader.ts` | `Reader`: values at each version's slot, `entities(view)` |
| `src/board.ts` | The board page's rows (`zone_orders_today@1`, consumer `ops_board_web`) |
| `src/vectors.ts` | The gate's H3-vectors answer |

```
node --test "test/*.test.ts"                   # unit tests (npm test)
bin/featctl validate --rule H3-vectors         # (repository root) this port against keys.py and the vectors
```

A change to `featurely/online/keys.py` changes `src/keys.ts` in the same commit, and
`clients/go/featread` too.
