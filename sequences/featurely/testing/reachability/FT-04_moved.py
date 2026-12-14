"""FT-04, L (PF8): members moved to another owner's plan in February keep their `<owner>:<n>` ids, so
the id's prefix is not the owner; the accounts source and the house directory say who is.

From FT-04's start state: `deploy --all`, `featctl query` of `stg.accounts` where `type = 'member_moved'`,
and `featurely.entities.load` (the directory the export folds with).
"""

import json

from _probe import done, featctl

from featurely import config, entities

seen = []
featctl("deploy", "--all")
rows = json.loads(featctl("query", "SELECT customer_id, owner_id, event_time FROM stg.accounts "
                                   "WHERE type = 'member_moved' ORDER BY event_time", "--json"))["rows"]
moved = [(member, owner) for member, owner, _ in rows if member.split(":")[0] != owner]
seen.append(f"member_moved changes: {len(rows)}; to an owner other than the id's prefix: {len(moved)}; e.g. {rows[:3]}")
directory = entities.load(config.load())
agree = [m for m, o in moved if directory.owner_of(m) == o]
seen.append(f"the directory's owner_of agrees with the move for {len(agree)} of {len(moved)}")
done("FT-04 members on another owner's plan than their id names", len(moved) > 0 and len(agree) == len(moved), seen)
