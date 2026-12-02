"""P2: the DynamoDB resource API rejects Python floats; numbers must be Decimal or int."""
from decimal import Decimal

from _probe import resource, table, uid, verdict

name = f"probe-p2-{uid()}"
table(name)
t = resource("dynamodb").Table(name)
error = None
try:
    t.put_item(Item={"pk": "float", "amount": 19.99})
except TypeError as exc:
    error = str(exc)
t.put_item(Item={"pk": "decimal", "amount": Decimal("19.99")})
t.put_item(Item={"pk": "int", "amount": 1999})
back = t.get_item(Key={"pk": "decimal"})["Item"]["amount"], t.get_item(Key={"pk": "int"})["Item"]["amount"]
print("float ->", error, "| read back:", back)
verdict("P2", bool(error) and "Float types are not supported" in error and back == (Decimal("19.99"), Decimal("1999")),
        f"put_item with a float raises TypeError ({error!r}); Decimal and int are stored and read back as Decimal")
