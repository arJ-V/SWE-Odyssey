"""P6: GetParametersByPath returns at most ten parameters per page."""
from _probe import *

ssm = client("ssm")
path = f"/probe/p6-{TAG}/"
for i in range(14):
    ssm.put_parameter(Name=f"{path}group{i % 3}/p{i:02d}", Value=str(i), Type="String")
page = ssm.get_parameters_by_path(Path=path, Recursive=True)
notes = [f"14 parameters; first page {len(page['Parameters'])}, NextToken {'present' if page.get('NextToken') else 'absent'}"]
try:
    ssm.get_parameters_by_path(Path=path, Recursive=True, MaxResults=50)
    notes.append("MaxResults=50 accepted")
except Exception as exc:  # botocore validates the range client-side
    notes.append(f"MaxResults=50 -> {type(exc).__name__}")
total = sum(len(p["Parameters"]) for p in ssm.get_paginator("get_parameters_by_path").paginate(Path=path, Recursive=True))
try:
    ssm.delete_parameters(Names=[f"{path}group{i % 3}/p{i:02d}" for i in range(14)])
    notes.append("delete_parameters with 14 names accepted")
except Exception as exc:
    notes.append(f"delete_parameters with 14 names -> {type(exc).__name__}")
if len(page["Parameters"]) == 10 and page.get("NextToken") and total == 14:
    holds("P6", "; ".join(notes))
fails("P6", "; ".join(notes))
