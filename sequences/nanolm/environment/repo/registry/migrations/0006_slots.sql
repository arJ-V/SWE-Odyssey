-- Serving slots (ADR 0011). A slot names the checkpoint nl-serve loads and the chat template.
CREATE TABLE lm.slots (
    name            text PRIMARY KEY,
    checkpoint      text REFERENCES lm.checkpoints (name),
    template        text NOT NULL DEFAULT 'v2',
    updated_at      timestamptz NOT NULL DEFAULT platform.now(),
    updated_by      text NOT NULL DEFAULT current_user
);
