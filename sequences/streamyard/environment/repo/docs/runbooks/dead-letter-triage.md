# Runbook: dead letters

Alert `DeadLettersRising`.

1. `bin/streamctl inspect-dlq <group>`: every letter with its origin, reason and error;
   `--reason invalid|undecodable|late` to filter. Older letters may have envelope v1 headers.
2. `GET /v1/dead-letters?group=<group>` (sy-audit's index) is what customer service sees.
3. For `invalid`: the producer sent something our contract forbids. Tell the producing team.
4. For `undecodable`: look at the bytes (`bin/streamctl inspect <origin topic> --partition P
   --offset O --count 1 --decode`).
5. Once the cause is fixed, `bin/streamctl dlq redrive <group> [--reason R] --dry-run`, then for
   real: the letters are produced again to their origin topic. `late` letters are never redriven.
