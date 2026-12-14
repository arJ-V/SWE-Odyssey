"""deploy/components/observability.py: the alarms it defines and how it converges them (fake CloudWatch,
SNS and Lambda; no emulator)."""

import importlib.util
import re
import sys
import unittest
from pathlib import Path

from botocore.exceptions import ClientError

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "deploy"))

import support  # noqa: E402
from common import metrics  # noqa: E402

_spec = importlib.util.spec_from_file_location("observability_under_test", REPO / "deploy" / "components" / "observability.py")
observability = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(observability)

RUNBOOK = REPO / observability.RUNBOOK
FUNCTIONS = ["ll-console", "ll-finance-reports", "ll-payout-returns", "ll-payouts", "ll-poster",
             "ll-processor-files", "ll-risk-rules", "ll-webhooks"]


class _Pages:
    def __init__(self, pages):
        self.pages = pages

    def paginate(self, **kwargs):
        return iter(self.pages(**kwargs))


class FakeLambda:
    def __init__(self, names):
        self.names = names

    def get_paginator(self, name):
        assert name == "list_functions"
        return _Pages(lambda: [{"Functions": [{"FunctionName": n} for n in self.names[:3]]},
                               {"Functions": [{"FunctionName": n} for n in self.names[3:]]}])


class FakeCloudWatch:
    def __init__(self, offered=True):
        self.offered, self.alarms = offered, {}

    def _check(self):
        if not self.offered:
            raise ClientError({"Error": {"Code": "InternalFailure",
                                         "Message": "Service 'cloudwatch' is not enabled."}}, "DescribeAlarms")

    def describe_alarms(self, MaxRecords=None, **kwargs):
        self._check()
        return {"MetricAlarms": []}

    def get_paginator(self, name):
        assert name == "describe_alarms"
        return _Pages(lambda AlarmNamePrefix: [{"MetricAlarms": [{"AlarmName": n} for n in sorted(self.alarms)
                                                                  if n.startswith(AlarmNamePrefix)]}])

    def put_metric_alarm(self, **alarm):
        self._check()
        self.alarms[alarm["AlarmName"]] = alarm

    def delete_alarms(self, AlarmNames):
        for name in AlarmNames:
            self.alarms.pop(name)


class FakeSNS:
    def __init__(self):
        self.topics = []

    def list_topics(self):
        return {"Topics": []}

    def create_topic(self, Name):
        self.topics.append(Name)
        return {"TopicArn": f"arn:aws:sns:us-east-1:000000000000:{Name}"}


class DefinitionsTest(unittest.TestCase):
    def setUp(self):
        self.alarms = observability.definitions(FUNCTIONS, "arn:topic")

    def test_names_are_unique_and_prefixed(self):
        names = [a["AlarmName"] for a in self.alarms]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(n.startswith(observability.PREFIX) for n in names))

    def test_every_function_has_errors_and_throttles(self):
        names = {a["AlarmName"] for a in self.alarms}
        for function in FUNCTIONS:
            self.assertIn(f"ll-alarm-{function}-errors", names)
            self.assertIn(f"ll-alarm-{function}-throttles", names)

    def test_the_posting_queues(self):
        by_name = {a["AlarmName"]: a for a in self.alarms}
        dlq = by_name["ll-alarm-posting-dead-letters"]
        self.assertEqual((dlq["Namespace"], dlq["Dimensions"], dlq["Threshold"]),
                         ("AWS/SQS", [{"Name": "QueueName", "Value": "ledger-dlq.fifo"}], 1.0))
        self.assertEqual(by_name["ll-alarm-posting-queue-behind"]["Dimensions"][0]["Value"], "ledger.fifo")

    def test_metric_alarms_name_catalogued_metrics_per_function(self):
        own = [a for a in self.alarms if a["Namespace"] == observability.NAMESPACE]
        self.assertEqual(len(own), len(observability.METRIC_ALARMS))
        self.assertEqual(observability.NAMESPACE, metrics.NAMESPACE)
        for alarm in own:
            self.assertIn(alarm["MetricName"], metrics.CATALOG)
            # metrics.document publishes every metric with the Function dimension alone, which is what alarms name
            self.assertEqual([d["Name"] for d in alarm["Dimensions"]], ["Function"])

    def test_metric_alarms_watch_the_function_that_publishes_the_metric(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import test_metric_call_sites as sites
        publisher = {}
        for _, node, tree in sites._call_sites():
            for name in sites._metric_names(node, tree):
                publisher.setdefault(name, set()).add(node.args[0].value)
        for suffix, function, metric, *_ in observability.METRIC_ALARMS:
            self.assertIn(function, publisher.get(metric, set()), f"{suffix}: {function} does not publish {metric}")

    def test_a_metric_alarm_is_left_out_when_its_function_is_not_there(self):
        names = {a["AlarmName"] for a in observability.definitions(["ll-poster"])}
        self.assertNotIn("ll-alarm-risk-contract-broken", names)
        self.assertIn("ll-alarm-posting-dead-letters", names)

    def test_every_alarm_cites_a_section_of_its_runbook(self):
        headings = set(re.findall(r"^### `([a-z-]+)`", RUNBOOK.read_text(), re.M))
        for alarm in self.alarms:
            section = re.search(r"section ([a-z-]+)\.$", alarm["AlarmDescription"]).group(1)
            self.assertIn(section, headings, alarm["AlarmName"])

    def test_alarms_notify_the_topic_both_ways(self):
        for alarm in self.alarms:
            self.assertEqual((alarm["AlarmActions"], alarm["OKActions"]), (["arn:topic"], ["arn:topic"]))
            self.assertEqual(alarm["TreatMissingData"], "notBreaching")


class DeployTest(unittest.TestCase):
    def install(self, cloudwatch):
        saved = dict(support._clients)
        self.addCleanup(lambda: (support._clients.clear(), support._clients.update(saved)))
        self.sns = FakeSNS()
        support._clients.update({"cloudwatch": cloudwatch, "sns": self.sns, "lambda": FakeLambda(FUNCTIONS)})

    def test_alarms_converge_and_stale_ones_go(self):
        cloudwatch = FakeCloudWatch()
        cloudwatch.alarms["ll-alarm-ll-retired-errors"] = {"AlarmName": "ll-alarm-ll-retired-errors"}
        cloudwatch.alarms["someone-elses-alarm"] = {"AlarmName": "someone-elses-alarm"}
        self.install(cloudwatch)
        observability.deploy()
        expected = {a["AlarmName"] for a in observability.definitions(FUNCTIONS)}
        self.assertEqual(set(cloudwatch.alarms) - {"someone-elses-alarm"}, expected)
        self.assertEqual(self.sns.topics, ["ll-alarms"])
        observability.deploy()
        self.assertEqual(set(cloudwatch.alarms) - {"someone-elses-alarm"}, expected)

    def test_an_endpoint_without_cloudwatch_gets_no_alarms(self):
        cloudwatch = FakeCloudWatch(offered=False)
        self.install(cloudwatch)
        observability.deploy()
        self.assertEqual((cloudwatch.alarms, self.sns.topics), ({}, []))


if __name__ == "__main__":
    unittest.main()
