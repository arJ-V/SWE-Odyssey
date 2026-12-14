"""The trainer: pretraining on a mixture, SFT on a dialog set (ADR 0006, ADR 0007, ADR 0008).

One step takes a batch of ``batch`` rows of ``block_size + 1`` tokens:

* pretraining: each row's shard set is drawn from the mixture (nanolm.data.sampler), and the set's
  reader gives the row its next document; the row is the document's first tokens and
  ``<|endoftext|>``, padded; padding is never a label;
* SFT: each row is the dialog set's next dialog, rendered with the recipe's template.

Every step's documents go to provenance (``lm.run_steps``) and to the run's log as
``step <n>: loss <x> docs <key> <key> ...``. A pretraining run reloads its mixture every
``reload_mixture_every`` steps and logs it when the mixture's row changed.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

import torch

from nanolm import runtime
from nanolm.data import loader, sampler
from nanolm.model.config import GPTConfig
from nanolm.model.gpt import GPT
from nanolm.registry import artifacts, db, records
from nanolm.sft import render
from nanolm.tok import specials, versions
from nanolm.train import checkpoint, provenance
from nanolm.train.cursor import DocOrder, Positions
from nanolm.train.recipes import dump
from nanolm.train.schedule import LRSchedule


class TrainError(RuntimeError):
    pass


class Trainer:
    def __init__(self, recipe: dict, run_name: str, *, register: bool = False, log: Callable[[str], None] | None = None):
        self.recipe = recipe
        self.run_name = run_name
        self.register = register
        self.kind = recipe["kind"]
        self.seed = int(recipe["seed"])
        runtime.init(self.seed)
        self.tokenizer_name = recipe["tokenizer"]
        self.data_name = recipe["mixture"] if self.kind == "pretrain" else recipe["data"]
        self.batch = int(recipe["batch"])
        self.lines: list[str] = []
        self._log = log or (lambda line: print(line, flush=True))
        self.model = GPT(GPTConfig())
        self.init_ckpt = None
        if recipe.get("init_from"):
            self.init_ckpt = records.checkpoint(recipe["init_from"])["name"]
            state = checkpoint.load(self.init_ckpt)
            self.model.load_state_dict(state["model"])
        self.optimizer = torch.optim.AdamW(self.model.parameters(), lr=float(recipe["lr"]),
                                           betas=tuple(recipe["betas"]), weight_decay=float(recipe["weight_decay"]))
        self.schedule = LRSchedule(recipe["lr"], recipe["min_lr"], recipe["warmup"], recipe["steps"])
        self.positions = Positions()
        self.step = 0
        self.spec: dict[str, float] = {}
        self.spec_sha = ""
        if self.kind == "pretrain":
            self.spec = dict(records.mixture(self.data_name)["spec"])
            self.spec_sha = records.spec_sha(self.spec)
        self._sets: dict[str, tuple] = {}
        self.writer: provenance.ProvenanceWriter | None = None
        self.tok = None

    # --- logging ---------------------------------------------------------------------------------

    def log(self, line: str) -> None:
        self.lines.append(line)
        self._log(line)

    # --- data ------------------------------------------------------------------------------------

    def _set(self, name: str):
        if name not in self._sets:
            data = loader.load(name)
            self._sets[name] = (data, DocOrder(self.seed, name, data.keys))
        return self._sets[name]

    def _tokenizer(self):
        if self.tok is None:
            self.tok = versions.load(self.tokenizer_name)
        return self.tok

    def reload_mixture(self) -> None:
        spec = dict(records.mixture(self.data_name)["spec"])
        sha = records.spec_sha(spec)
        if sha != self.spec_sha:
            self.log(f"step {self.step}: mixture {self.data_name} changed (sha {self.spec_sha[:4]}..→{sha[:4]}..), reloaded")
            self.spec, self.spec_sha = spec, sha

    def next_batch(self) -> tuple[torch.Tensor, torch.Tensor, list[str]]:
        block = self.model.cfg.block_size
        eot = specials.id(specials.ENDOFTEXT)
        xs, ys, keys = [], [], []
        if self.kind == "pretrain":
            sources = sampler.choose(self.seed, self.step, self.spec, self.batch)
        else:
            sources = [self.data_name] * self.batch
        for name in sources:
            data, order = self._set(name)
            doc = data.docs[order.index(self.positions.take(name))]
            keys.append(doc["key"])
            if self.kind == "pretrain":
                ids = [int(t) for t in doc["tokens"][:block]] + [eot]
                labels = [1] * len(ids)
            else:
                ids, labels = self._render(doc)
            ids, labels = ids[:block + 1], labels[:block + 1]
            x = ids[:-1]
            y = [ids[i + 1] if labels[i + 1] else -100 for i in range(len(ids) - 1)]
            x += [eot] * (block - len(x))
            y += [-100] * (block - len(y))
            xs.append(x)
            ys.append(y)
        return torch.tensor(xs, dtype=torch.long), torch.tensor(ys, dtype=torch.long), keys

    def _render(self, doc: dict) -> tuple[list[int], list[int]]:
        turns, masks_, pos = [], [], 0
        tokens, mask = doc["tokens"], doc.get("mask")
        for role, n in doc["turns"]:
            turns.append((role, [int(t) for t in tokens[pos:pos + n]]))
            masks_.append([int(m) for m in mask[pos:pos + n]] if mask is not None else [1] * n)
            pos += n
        return render.render(turns, masks_, self.recipe["template"], self._tokenizer())

    # --- one step --------------------------------------------------------------------------------

    def train_step(self) -> tuple[float, list[str]]:
        x, y, keys = self.next_batch()
        lr = self.schedule.lr()
        for group in self.optimizer.param_groups:
            group["lr"] = lr
        _, loss = self.model(x, y)
        self.optimizer.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(self.model.parameters(), float(self.recipe["grad_clip"]))
        self.optimizer.step()
        self.schedule.step()
        return float(loss.item()), keys

    # --- the loop --------------------------------------------------------------------------------

    def start_run(self, *, status: str = "running", notes: str = "", tags: list[str] | None = None) -> None:
        """Register the run (registered runs only)."""
        db.execute("""INSERT INTO lm.runs (name, kind, recipe, mixture, data, tokenizer, init_from, seed,
                                          steps_planned, status, notes, tags)
                      VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                   (self.run_name, self.kind, dump(self.recipe), self.recipe.get("mixture"), self.recipe.get("data"),
                    self.tokenizer_name, self.init_ckpt, self.seed, int(self.recipe["steps"]),
                    status, notes, tags or []))

    def train(self, steps: int, *, hooks: dict[int, Callable] | None = None, out_dir: Path | None = None,
              save_every: int = 0) -> None:
        """Run ``steps`` steps from the current step."""
        if self.register and self.writer is None:
            self.writer = provenance.ProvenanceWriter(self.run_name, log=self.log)
        reload_every = int(self.recipe.get("reload_mixture_every") or 0)
        ckpt_every = int(self.recipe.get("checkpoint_every") or 0)
        optim_every = int(self.recipe.get("optimizer_every") or 0)
        end = self.step + steps
        while self.step < end:
            if hooks and self.step in hooks:
                hooks[self.step](self)
            if self.kind == "pretrain" and reload_every and self.step and self.step % reload_every == 0:
                self.reload_mixture()
            step = self.step
            loss, keys = self.train_step()
            provenance.record(self.writer, step, keys)
            self.step += 1
            self.log(f"step {step}: loss {loss:.4f} docs {' '.join(keys)}")
            if self.register and ckpt_every and self.step % ckpt_every == 0:
                keep_optim = bool(optim_every) and self.step % optim_every == 0
                checkpoint.save(self, name=f"{self.run_name}@{self.step}", tokenizer=self.tokenizer_name,
                                with_optimizer=keep_optim, parent=self.init_ckpt)
            if out_dir is not None and save_every and self.step % save_every == 0:
                checkpoint.write_file(self, Path(out_dir) / f"step_{self.step}.pt")

    def finish(self, status: str = "finished", *, final: bool = True) -> None:
        """Close a registered run: final checkpoint, log artifact, status."""
        if not self.register:
            return
        if final:
            checkpoint.save(self, name=f"{self.run_name}@final", tokenizer=self.tokenizer_name,
                            with_optimizer=False, parent=self.init_ckpt)
        text = "\n".join(self.lines) + "\n"
        previous = records.run(self.run_name)["log"]
        parents = []
        if previous:
            text = artifacts.get(previous).decode() + text
            parents.append(previous)
        log_sha = artifacts.put(text.encode(), "log", parents=parents, built_by_run=self.run_name,
                                meta={"run": self.run_name})
        db.execute("UPDATE lm.runs SET status = %s, log = %s, ended_at = platform.now() WHERE name = %s",
                   (status, log_sha, self.run_name))
        if self.writer is not None:
            self.writer.close()


def run_recipe(recipe: dict, run_name: str, *, steps: int | None = None, register: bool = False,
               out_dir: Path | None = None, save_every: int = 0, log=None) -> Trainer:
    trainer = Trainer(recipe, run_name, register=register, log=log)
    if register:
        trainer.start_run()
    trainer.train(int(steps if steps is not None else recipe["steps"]), out_dir=out_dir, save_every=save_every)
    if register:
        trainer.finish("finished")
    return trainer


def eprint(*args) -> None:
    print(*args, file=sys.stderr)
