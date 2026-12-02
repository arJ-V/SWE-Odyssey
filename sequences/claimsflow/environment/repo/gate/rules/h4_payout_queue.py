"""H4: payouts reach the payout queue through common/payouts.py (docs/adr/0004-payout-identity.md).

enqueue() is what gives a message its payout identity and its policy's message group. A send from
anywhere else can carry neither.
"""

import re
from pathlib import Path

from gate.engine import Finding

RULE = "H4-payout-queue"
OWNER = "common/payouts.py"
NAMES_QUEUE = re.compile(r"PAYOUTS_QUEUE|payouts\.fifo")
SENDS = re.compile(r"\.(send_message|send_message_batch)\s*\(")


def check(repo: Path) -> list[Finding]:
    findings = []
    for directory in ("common", "services", "tools", "bin"):
        for path in sorted((repo / directory).rglob("*")):
            if not path.is_file() or path.suffix not in (".py", "") or "__pycache__" in path.parts:
                continue
            where = path.relative_to(repo).as_posix()
            if where in (OWNER, "common/config.py"):
                continue
            try:
                text = path.read_text()
            except UnicodeDecodeError:
                continue
            if NAMES_QUEUE.search(text) and SENDS.search(text):
                findings.append(Finding(RULE, where, "sends to the payout queue outside common/payouts.py"))
    return findings
