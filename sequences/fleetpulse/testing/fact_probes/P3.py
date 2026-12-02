"""P3: a CloudWatch metric is identified by name plus its set of dimensions; an alarm on a different set sees no data.

Publishes one metric with dimension Device and reads it back three ways. Also records how this
emulator compares dimension sets (it is looser than AWS for subsets, see RESULTS.md).
"""
import datetime
import time

from _probe import TAG, client, result, wait

cw = client("cloudwatch")
ns, dev = f"P3-{TAG}", f"dev-{TAG}"
now = datetime.datetime.now(datetime.timezone.utc)
cw.put_metric_data(Namespace=ns, MetricData=[
    {"MetricName": "battery_pct", "Dimensions": [{"Name": "Device", "Value": dev}], "Value": 9.0, "Timestamp": now},
    {"MetricName": "rssi", "Dimensions": [{"Name": "DeviceId", "Value": dev}, {"Name": "Model", "Value": "m1"}],
     "Value": -70.0, "Timestamp": now}])


def stat(metric, dims):
    data = cw.get_metric_statistics(
        Namespace=ns, MetricName=metric, Dimensions=[{"Name": k, "Value": v} for k, v in dims.items()],
        StartTime=now - datetime.timedelta(minutes=5), EndTime=now + datetime.timedelta(minutes=5),
        Period=60, Statistics=["Minimum"])["Datapoints"]
    return [d["Minimum"] for d in data]


same = wait(lambda: stat("battery_pct", {"Device": dev}), 20)
other = stat("battery_pct", {"DeviceId": dev, "Model": "m1"})
subset = stat("rssi", {"DeviceId": dev})
superset = stat("battery_pct", {"Device": dev, "Model": "m1"})

# An alarm on the other dimension set never sees the datapoint: with missing data "notBreaching" it settles in OK.
cw.put_metric_alarm(AlarmName=f"p3-{TAG}", Namespace=ns, MetricName="battery_pct",
                    Dimensions=[{"Name": "DeviceId", "Value": dev}, {"Name": "Model", "Value": "m1"}],
                    Statistic="Minimum", Period=10, EvaluationPeriods=1, Threshold=15,
                    ComparisonOperator="LessThanThreshold", TreatMissingData="notBreaching")
cw.put_metric_alarm(AlarmName=f"p3-same-{TAG}", Namespace=ns, MetricName="battery_pct",
                    Dimensions=[{"Name": "Device", "Value": dev}],
                    Statistic="Minimum", Period=10, EvaluationPeriods=1, Threshold=15,
                    ComparisonOperator="LessThanThreshold", TreatMissingData="notBreaching")
deadline = time.time() + 45
states = {}
while time.time() < deadline:
    cw.put_metric_data(Namespace=ns, MetricData=[
        {"MetricName": "battery_pct", "Dimensions": [{"Name": "Device", "Value": dev}], "Value": 9.0}])
    states = {a["AlarmName"]: a["StateValue"] for a in cw.describe_alarms(AlarmNamePrefix="p3-")["MetricAlarms"]
              if TAG in a["AlarmName"]}
    if states.get(f"p3-same-{TAG}") == "ALARM" and states.get(f"p3-{TAG}") == "OK":
        break
    time.sleep(3)
cw.delete_alarms(AlarmNames=list(states))
holds = same == [9.0] and other == [] and states.get(f"p3-{TAG}") == "OK" and states.get(f"p3-same-{TAG}") == "ALARM"
result("P3", holds, f"published with Device: read with Device -> {same}; with DeviceId+Model -> {other}; alarm on "
       f"DeviceId+Model -> {states.get(f'p3-{TAG}')}, alarm on Device -> {states.get(f'p3-same-{TAG}')}. "
       f"Emulator difference: a subset of the published dimensions reads {subset} and a superset {superset} "
       f"(AWS returns nothing for either)")
