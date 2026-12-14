import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for var in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ.setdefault(var, "1")

FIXTURES = ROOT / "dev" / "fixtures"


def pytest_configure(config):
    config.addinivalue_line("markers", "registry: needs a registry and store (production identity)")


@pytest.fixture(scope="session")
def fixture_docs():
    import json
    return [json.loads(line) for line in (FIXTURES / "docs.jsonl").read_text().splitlines() if line.strip()]


@pytest.fixture(scope="session")
def small_tok(fixture_docs):
    from nanolm.tok import bpe
    return bpe.train("tok-test", [d["text"] for d in fixture_docs], base_vocab=512, normaliser="nfkc",
                     specials={"<|endoftext|>": 2048, "<|pad|>": 2049})
