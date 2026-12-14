import pytest

from nanolm.tok import bpe, specials


def test_round_trip(small_tok, fixture_docs):
    for d in fixture_docs[:50]:
        assert small_tok.decode(small_tok.encode(d["text"])) == d["text"]


def test_training_is_deterministic(fixture_docs):
    a = bpe.train("a", [d["text"] for d in fixture_docs], base_vocab=400)
    b = bpe.train("b", [d["text"] for d in fixture_docs], base_vocab=400)
    assert a.merges == b.merges


def test_special_text_refused_unless_allowed(small_tok):
    with pytest.raises(bpe.SpecialTokenError):
        small_tok.encode("end <|endoftext|>")
    ids = small_tok.encode("end <|endoftext|>", allow_special=True)
    assert ids[-1] == specials.id(specials.ENDOFTEXT)


def test_ordinary_encoding_never_yields_specials(small_tok):
    ids = small_tok.encode_ordinary("<|endoftext|>")
    assert specials.id(specials.ENDOFTEXT) not in ids


def test_specials_registry_is_contiguous():
    ids = [e["id"] for e in specials.entries()]
    assert ids == list(range(specials.BASE_VOCAB, specials.BASE_VOCAB + len(ids)))


def test_padded_vocab():
    assert specials.padded_vocab(2050) == 2112
    assert specials.padded_vocab(2112) == 2112
    assert specials.padded_vocab(2113) == 2176


def test_serialisation(small_tok):
    again = bpe.Tokenizer.from_json(small_tok.to_json())
    assert again.merges == small_tok.merges and again.specials == small_tok.specials
