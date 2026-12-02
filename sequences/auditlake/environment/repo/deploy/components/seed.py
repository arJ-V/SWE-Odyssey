"""Sample data: Lambda `al-seeder`, run once per environment (docs/runbooks/seed-data.md)."""

import support

ORDER = 90


def deploy() -> None:
    support.deploy_service("seeder")
    result = support.invoke("al-seeder", {})
    if not result.get("seeded"):
        support.log(f"sample data already present (anchor date {result.get('anchor')})")
        return
    support.log(f"seeded {result['events_written']} events, anchor date {result['anchor']}")
    # Bring the new environment to where a running one would be: replay its maintenance history.
    for request in result.get("maintenance") or []:
        answer = support.invoke("al-ops", request)
        support.log(f"maintenance {request['op']}: {answer.get('status')}")
