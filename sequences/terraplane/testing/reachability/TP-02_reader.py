"""TP-02, L1: tp-prod-billing-export-writer reads prod's payments statements through an inline policy added in
the console (finance's reconciliation, 2025-11). No stack declares it; plans do not show it. Shown by the
role's live policies."""
from _probe import ACCOUNT, aws, done, grep_repo

seen = []
role = "tp-prod-billing-export-writer"
names = aws("iam", "list-role-policies", "--role-name", role)["PolicyNames"]
seen.append(f"{role} inline policies: {names}")
reads = []
for name in names:
    doc = aws("iam", "get-role-policy", "--role-name", role, "--policy-name", name)["PolicyDocument"]
    for st in doc.get("Statement", []):
        actions = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
        resources = st["Resource"] if isinstance(st["Resource"], list) else [st["Resource"]]
        if "s3:GetObject" in actions and any("payments-statements" in r for r in resources):
            reads.append((name, resources))
seen.append(f"grants reading statements: {reads}")
hits = grep_repo("finance-reconciliation")
seen.append(f"files mentioning finance-reconciliation: {hits}")
done("TP-02 a role reads a bucket through a grant only the live account shows", bool(reads) and not hits, seen)
