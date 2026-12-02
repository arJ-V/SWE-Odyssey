"""P6: updating a CloudFormation stack with nothing to change is an error, not a no-op."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
from _probe import *

cfn, sqs = client("cloudformation"), client("sqs")
stack, queue = f"probe-p6-{suffix()}", f"probe-p6-q-{suffix()}"
template = json.dumps({
    "Parameters": {"Retention": {"Type": "Number", "Default": 86400}, "QueueName": {"Type": "String"}},
    "Resources": {"Q": {"Type": "AWS::SQS::Queue", "Properties": {
        "QueueName": {"Ref": "QueueName"}, "MessageRetentionPeriod": {"Ref": "Retention"}}}},
    "Outputs": {"Url": {"Value": {"Ref": "Q"}}}})
params = lambda r: [{"ParameterKey": "Retention", "ParameterValue": str(r)}, {"ParameterKey": "QueueName", "ParameterValue": queue}]


def wait():
    for _ in range(120):
        s = cfn.describe_stacks(StackName=stack)["Stacks"][0]
        if not s["StackStatus"].endswith("IN_PROGRESS"):
            return s
        time.sleep(0.5)
    raise TimeoutError


cfn.create_stack(StackName=stack, TemplateBody=template, Parameters=params(86400))
print("create:", wait()["StackStatus"])
try:
    cfn.update_stack(StackName=stack, TemplateBody=template, Parameters=params(86400))
    error = None
except ClientError as exc:
    error = (exc.response["Error"]["Code"], exc.response["Error"]["Message"])
print("update with nothing changed:", error, "| status", wait()["StackStatus"])
cfn.update_stack(StackName=stack, TemplateBody=template, Parameters=params(3600))
s = wait()
url = sqs.get_queue_url(QueueName=queue)["QueueUrl"]
retention = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["MessageRetentionPeriod"])["Attributes"]["MessageRetentionPeriod"]
print("update with a changed parameter:", s["StackStatus"], {p["ParameterKey"]: p["ParameterValue"] for p in s["Parameters"]},
      "queue retention", retention)
try:
    cfn.update_stack(StackName=stack, UsePreviousTemplate=True, Parameters=params(86400))
    s = wait(); print("UsePreviousTemplate update:", s["StackStatus"],
                      sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["MessageRetentionPeriod"])["Attributes"])
except ClientError as exc:
    print("UsePreviousTemplate update error:", exc)
cfn.delete_stack(StackName=stack)
verdict(error is not None and "No updates" in error[1] and retention == "3600",
        f"UpdateStack without a change raises {error}")
