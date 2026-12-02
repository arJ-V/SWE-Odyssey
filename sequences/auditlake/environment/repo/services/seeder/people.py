"""The invented tenants and people of the sample data."""

TENANTS = {
    # tenant id: (share of all events, mail domain, address block)
    "t-acme": (0.58, "acme-freight.example", "203.0.113."),
    "t-borealis": (0.16, "borealis-labs.example", "198.51.100."),
    "t-harbor": (0.13, "harborline.example", "203.0.113."),
    "t-nimbus": (0.13, "nimbus-retail.example", "198.51.100."),
}

FIRST = ["dana", "milo", "priya", "tomas", "ingrid", "kofi", "yuki", "leila", "arne", "soraya",
         "bram", "nadia", "oskar", "wren", "felix", "amara", "jonas", "tessa", "idris", "maeve"]
LAST = ["whitlock", "okafor"]

ROLES = ["billing-admin", "auditor", "support", "owner"]
SCOPES = ["read", "read write", "admin"]


def people(tenant: str) -> list[dict]:
    """Forty people per tenant, each with a mail address and a usual IP address."""
    _, domain, block = TENANTS[tenant]
    offset = 10 + 50 * (sorted(TENANTS).index(tenant) % 2)
    found = []
    for index, (last, first) in enumerate((last, first) for last in LAST for first in FIRST):
        found.append({"email": f"{first}.{last}@{domain}", "ip": f"{block}{offset + index}"})
    return found
