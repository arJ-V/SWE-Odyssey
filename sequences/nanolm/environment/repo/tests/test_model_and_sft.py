import torch

from nanolm import runtime
from nanolm.model.config import GPTConfig
from nanolm.model.gpt import GPT
from nanolm.sft import masks, render


def test_forward_is_causal():
    runtime.init(0)
    model = GPT(GPTConfig()).eval()
    x = torch.randint(0, 2000, (1, 16))
    y = x.clone()
    y[0, 10:] = 7
    with torch.no_grad():
        a, _ = model(x)
        b, _ = model(y)
    assert torch.equal(a[0, :10], b[0, :10])


def test_labels_only_on_assistant_turns():
    assert masks.turn_label_mask("user", "hi", 3) == [0, 0, 0]
    assert masks.turn_label_mask("assistant", "hello", 2) == [1, 1]


def test_render_v2(small_tok):
    turns = [("user", small_tok.encode_ordinary("How?")), ("assistant", small_tok.encode_ordinary("Like this."))]
    ids, labels = render.render(turns, [[0] * len(turns[0][1]), [1] * len(turns[1][1])], "v2", small_tok)
    assert len(ids) == len(labels)
    assert small_tok.decode(ids[:-1]).startswith("### User:\nHow?")
    assert labels[-1] == 1
