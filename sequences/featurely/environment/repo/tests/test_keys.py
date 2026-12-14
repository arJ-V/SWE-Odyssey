from featurely.online import keys


def test_layout():
    assert keys.online_key("customer_core", "c_000001") == "fl:customer_core:c_000001"
    assert keys.bucket_key("zone_demand", "z_harbor_01") == "fl:st:zone_demand:z_harbor_01"
    assert keys.state_key("cursor", "orders") == "fl:_sys:cursor:orders"
    assert keys.counter_field("zone_orders_today", "20260302", "count") == "zone_orders_today|20260302|count"


def test_decode_plain_ids():
    decoded = keys.decode_key("fl:customer_core:c_000001")
    assert (decoded.kind, decoded.view, decoded.entity_id) == ("values", "customer_core", "c_000001")
    decoded = keys.decode_key(b"fl:st:zone_demand:z_harbor_01")
    assert (decoded.kind, decoded.view, decoded.entity_id) == ("counters", "zone_demand", "z_harbor_01")
    assert keys.decode_key("fl:_sys:key_format").kind == "system"
    assert keys.decode_key("other:key") is None


def test_counter_fields_parse():
    assert keys.parse_counter_field(b"zone_orders_today|20260302|count") == ("zone_orders_today", "20260302", "count")
    assert keys.parse_counter_field("customer_sessions_30d") is None


def test_slots_are_built_from_the_builders():
    batch = {"name": "customer_sessions_30d", "version": 1, "view": "customer_core", "mode": "batch", "online": True}
    assert keys.slot(batch)["value"] == [keys.online_key("customer_core", "{entity}"), "customer_sessions_30d"]
    offline = dict(batch, online=False)
    assert keys.slot(offline) is None
