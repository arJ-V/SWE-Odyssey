# Runbook: resume a run

1. `lmctl runs show <run>`: status, recipe, checkpoints (which kept optimizer state).
2. `lmctl train resume <run> --dry-run --steps 3`: the checkpoint it would resume from, the
   readers' positions and the sources of the next steps.
3. `lmctl train resume <run>`: continues with the run's recorded recipe until its planned steps,
   registering checkpoints as the recipe says.

`lmctl train check-resume <recipe> --steps 20 --at 10` checks that the code resumes exactly for a
recipe (ADR 0006). Run it for every recipe after any change to training code.
