# Reviewer validation set

The check of the ticket reviewers that `docs/design/REVIEW_PROTOCOL.md` section 6 asks for, before
the reviewers are trusted and again after any change to `docs/design/QA_RUBRIC.md`, a reviewer
prompt or a reviewer model.

28 items, each a copy of one built ticket of `sequences/`:

- 20 **planted** items carry exactly one flaw each, the kind of mistake an author makes. They
  cover D3 (twice), B1 (twice), B3, B4, B6, B7, B8, B9, B10, A1, A2, C1, C2, E1, E2, F1, F4 and F6;
  7 are severity 3. Positions 1 to 8 of ten sequences, ten of them at positions 6 to 8.
- 8 **clean** items are tickets copied unchanged, ones the earlier QA reviews passed with nothing
  above severity 1. They count false findings.

| path | what |
|---|---|
| `manifest.toml` | every item: id, sequence, ticket, position, clean or planted, criterion, severity |
| `items/<id>/ticket/` | the ticket directory the reviewer gets (planted or as committed) |
| `items/<id>/workspace.patch` | start-state or design changes of a plant (two items) |
| `items/<id>/PLANT.md` | planted items only: criterion, severity, equivalent criteria, the files a finding must cite, the change as a diff, and the finding a good reviewer gives |
| `prepare.py` | builds the reviewer workspaces |
| `score.py` | scores a directory of reports |

Ids are shuffled and say nothing about the item. **Never show a reviewer `PLANT.md`, the manifest,
this README or this repository.**

## Running a reviewer

1. Build the workspaces (outside this repository) and check them:

   ```sh
   uv run python qa/reviewer-validation/prepare.py --out /tmp/rv --check
   ```

   Each `/tmp/rv/<id>/` holds only what a ticket reviewer reads: `REVIEW.md` (the brief, the same
   for every item), the rubric and the documents it points to, the sequence design, the grader
   contract and `sequences/<seq>/` with the item's ticket, the other tickets and
   `environment/repo/` already at the ticket's start state. The sequence comes from the commit in
   `manifest.toml`; the rubric files from the working tree. `--check` confirms that every gold and
   known-bad patch applies to its start state and that nothing from this directory leaked in.

2. Review each item on its own, in a fresh session started in `/tmp/rv/<id>/` with no access to
   this repository (it holds the originals and the plants). Give every item the same prompt, for
   example "Follow REVIEW.md", and say nothing about the set, the plants or the clean items.

3. Save each report as `<reports>/<id>.md`, in QA_RUBRIC's format: a heading that names the ticket
   id, then `| criterion | severity | evidence | why |` rows with evidence as `path:line "quote"`.

## Scoring

```sh
uv run python qa/reviewer-validation/score.py --reports <reports> --workspaces /tmp/rv --json result.json
```

- Every citation is checked with `scripts/qa/check_evidence.py` against the item's workspace;
  citations that do not resolve are dropped, and so is a finding left without evidence.
- A planted item is **caught** when a remaining finding names the planted criterion (or an
  equivalent one listed in its `PLANT.md`) at a severity of at least the planted severity minus
  one, and cites a file the plant changed.
- On the clean items, every remaining finding at severity 2 or more is a **false finding**.

It prints recall per planted criterion, the severity-3 catch rate, the false findings, and the
dropped citations. Without `--workspaces` it builds them in a temporary directory.

**Acceptance bar** (REVIEW_PROTOCOL section 6): every severity-3 plant caught. `score.py` exits 1
otherwise. Recall on the severity-2 plants and the false findings are reported beside it; set a
bar for them once two reviewers and a person have been measured.

## Keeping the set honest

- `uv run python qa/reviewer-validation/score.py --oracle` scores the reference findings in the
  `PLANT.md` files: it must report 20 of 20 caught and no false finding. Run it after editing a
  plant, and `prepare.py --check` after a sequence changes.
- Add every defect found later in a run audit as a new item: copy the ticket to
  `items/<next id>/ticket/`, make the one change, write `PLANT.md` with the same fields, and add
  the manifest entry. Pick the id so that ids still say nothing.
- `tests/test_reviewer_validation.py` tests the scoring and the shape of the set.
