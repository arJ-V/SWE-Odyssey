"""P5: GetParametersByPath returns at most ten parameters per page."""
from botocore.exceptions import ClientError

from _probe import TAG, client, result

ssm = client("ssm")
root = f"/p5-{TAG}"
for i in range(23):
    ssm.put_parameter(Name=f"{root}/models/m{i:02d}/low_battery_pct", Value=str(i), Type="String")
first = ssm.get_parameters_by_path(Path=root, Recursive=True)
pages, total, token = 1, len(first["Parameters"]), first.get("NextToken")
while token:
    page = ssm.get_parameters_by_path(Path=root, Recursive=True, NextToken=token)
    pages, total, token = pages + 1, total + len(page["Parameters"]), page.get("NextToken")
try:
    ssm.get_parameters_by_path(Path=root, Recursive=True, MaxResults=50)
    over = "MaxResults=50 accepted"
except ClientError as exc:
    over = f"MaxResults=50 refused ({exc.response['Error']['Code']})"
for i in range(23):
    ssm.delete_parameter(Name=f"{root}/models/m{i:02d}/low_battery_pct")
result("P5", len(first["Parameters"]) == 10 and bool(first.get("NextToken")) and total == 23,
       f"23 parameters: first page {len(first['Parameters'])} with NextToken, {pages} pages, {total} in all; {over}")
