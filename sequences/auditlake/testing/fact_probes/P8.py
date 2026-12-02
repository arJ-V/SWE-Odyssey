"""P8: a conditional put is the only safe way to claim a part number when two writers race.

Sixteen writers claim the same key at once: with attribute_not_exists exactly one wins and the
rest get ConditionalCheckFailedException; a read-then-put lets several believe they won.
Also shows that two concurrent invocations of one function run in two execution environments.
"""
import json
import threading
import time

from botocore.exceptions import ClientError

from _probe import client, done, function, suffix

s = suffix()
ddb, table = client("dynamodb"), f"probe-p8-{s}"
ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "part", "KeyType": "RANGE"}],
                 AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "part", "AttributeType": "S"}],
                 BillingMode="PAY_PER_REQUEST")
ddb.get_waiter("table_exists").wait(TableName=table)
barrier = threading.Barrier(16)
wins = {"conditional": [], "read_then_put": []}


def conditional(i):
    barrier.wait()
    try:
        ddb.put_item(TableName=table, Item={"pk": {"S": "p"}, "part": {"S": "00001"}, "writer": {"N": str(i)}},
                     ConditionExpression="attribute_not_exists(pk)")
        wins["conditional"].append(i)
    except ClientError as exc:
        assert exc.response["Error"]["Code"] == "ConditionalCheckFailedException", exc


def read_then_put(i):
    barrier.wait()
    if "Item" not in ddb.get_item(TableName=table, Key={"pk": {"S": "q"}, "part": {"S": "00001"}}, ConsistentRead=True):
        ddb.put_item(TableName=table, Item={"pk": {"S": "q"}, "part": {"S": "00001"}, "writer": {"N": str(i)}})
        wins["read_then_put"].append(i)


for target in (conditional, read_then_put):
    threads = [threading.Thread(target=target, args=(i,)) for i in range(16)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    barrier.reset()
print("winners:", {k: len(v) for k, v in wins.items()})

fn = f"probe-p8-fn-{s}"
function(fn, 'import time, socket\ndef handle(event, context):\n    time.sleep(3)\n    return socket.gethostname()\n')
lam, hosts, spans = client("lambda"), [], []


def call():
    start = time.time()
    hosts.append(json.loads(lam.invoke(FunctionName=fn)["Payload"].read()))
    spans.append((round(start % 1000, 1), round(time.time() % 1000, 1)))


for round_ in range(2):
    threads = [threading.Thread(target=call) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
print("execution environments:", hosts, "spans:", spans)
done(len(wins["conditional"]) == 1 and len(set(hosts[-2:])) == 2,
     f"conditional put: 1 winner of 16; read-then-put: {len(wins['read_then_put'])} of 16 believed they won; "
     f"two concurrent invocations ran in {len(set(hosts[-2:]))} environments")
