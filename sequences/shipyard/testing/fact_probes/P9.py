"""P9: GetParametersByPath returns at most ten parameters per page."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
from _probe import *

ssm = client("ssm")
root = f"/probe-p9-{suffix()}/config"
for i in range(14):
    ssm.put_parameter(Name=f"{root}/key{i:02d}", Value=str(i), Type="String")
first = ssm.get_parameters_by_path(Path=root)
total, token, pages = len(first["Parameters"]), first.get("NextToken"), 1
while token:
    page = ssm.get_parameters_by_path(Path=root, NextToken=token)
    total, token, pages = total + len(page["Parameters"]), page.get("NextToken"), pages + 1
try:
    ssm.get_parameters_by_path(Path=root, MaxResults=50)
    over = "accepted"
except Exception as exc:
    over = f"refused ({type(exc).__name__})"
ssm.delete_parameters(Names=[f"{root}/key{i:02d}" for i in range(10)])
ssm.delete_parameters(Names=[f"{root}/key{i:02d}" for i in range(10, 14)])
print(f"14 parameters: first page {len(first['Parameters'])}, NextToken {'present' if first.get('NextToken') else 'absent'}, "
      f"{pages} pages, {total} in all; MaxResults=50 {over}")
verdict(len(first["Parameters"]) == 10 and total == 14, "the first page holds ten of fourteen parameters")
