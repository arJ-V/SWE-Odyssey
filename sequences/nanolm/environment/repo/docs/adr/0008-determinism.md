# ADR 0008: Determinism

Status: accepted (2025-09)

## Decision

* Every entry point calls `nanolm.runtime.init(seed)`: one thread (`torch.set_num_threads(1)`,
  `OMP_NUM_THREADS=MKL_NUM_THREADS=1`), `torch.use_deterministic_algorithms(True)`, seeded torch.
* Every sampler uses `runtime.rng(seed, *keys)`, a `numpy.random.Generator(PCG64)` keyed by blake2b
  of the keys, and integer draws only, so a draw is the same on every host.
* Nothing stores the wall clock: time in the registry is `platform.now()`.
* Same tree, same production, same command: same bytes.
