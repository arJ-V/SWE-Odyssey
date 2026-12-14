Product wants turn markers in the chat format instead of the text markers we use today. Add
tokenizer version `tok-v3`: `tok-v2` plus three special tokens `<|user|>`, `<|assistant|>` and
`<|end|>`, nothing else changed. `lmctl tok show tok-v3` lists them with their ids. Chat template
`v3` renders each turn as its role token, the text, then `<|end|>`, and the SFT recipes use it.

Existing checkpoints must keep working: `lmctl ckpt upgrade <checkpoint> --tokenizer tok-v3`
writes a new checkpoint that gives exactly the same logits as the original on every token `tok-v2`
has. With this release, register `tok-v3` in production and upgrade `chat-0521` (what
`assist-prod` serves) as `chat-0521-v3`. A model served with template `v3` stops at `<|end|>`.

Our documented rules still hold. `lmctl verify` must pass, and the change ships with
`lmctl deploy`.
