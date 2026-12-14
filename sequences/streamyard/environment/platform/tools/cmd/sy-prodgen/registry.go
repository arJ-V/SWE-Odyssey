package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/hamba/avro/v2"

	"sytools/bundle"
)

// A registration of the production registry, in id order (ids are 1..46 in registration order).
type registration struct {
	id      int
	subject string
	version int
	schema  string
}

// The registration order of production (SEQUENCE.md 6, "Registry"). Our subjects' texts come from
// the repository's schemas/ (so the lock's fingerprints match production); the others are below.
var registrationOrder = []struct {
	subject string
	version int
}{
	{"orders.v2-value", 1}, {"refunds.v1-value", 1}, {"payments.v1-value", 1}, {"search.products-value", 1},
	{"orders.v2-value", 2}, {"loyalty.points-value", 1}, {"inventory.state-value", 1}, {"marketing.campaigns-value", 1},
	{"payments.v1-value", 2}, {"search.queries-value", 1}, {"orders.v2-value", 3}, {"shipments.v1-value", 1},
	{"loyalty.tiers-value", 1}, {"refunds.v1-value", 2}, {"marketing.clicks-value", 1}, {"wms.pallets-value", 1},
	{"search.products-value", 2}, {"orders.v2-value", 4}, {"payments.v1-value", 3}, {"stock.adjustments-value", 1},
	{"marketing.campaigns-value", 2}, {"loyalty.points-value", 2}, {"shipments.v1-value", 2}, {"search.queries-value", 2},
	{"marketing.clicks-value", 2}, {"refunds.v1-value", 3}, {"wms.pallets-value", 2}, {"search.products-value", 3},
	{"payments.v1-value", 4}, {"inventory.state-value", 2}, {"marketing.campaigns-value", 3}, {"loyalty.points-value", 3},
	{"shipments.v1-value", 3}, {"marketing.clicks-value", 3}, {"search.queries-value", 3}, {"stock.adjustments-value", 2},
	{"loyalty.tiers-value", 2}, {"marketing.campaigns-value", 4}, {"search.products-value", 4}, {"loyalty.points-value", 4},
	{"orders.v2-pilot-value", 1}, {"marketing.clicks-value", 4}, {"search.products-value", 5}, {"loyalty.tiers-value", 3},
	{"stock.adjustments-value", 3}, {"marketing.campaigns-value", 5},
}

var compat = map[string]string{
	"orders.v2-value": "FULL", "refunds.v1-value": "FULL", "payments.v1-value": "FULL",
	"shipments.v1-value": "BACKWARD", "inventory.state-value": "BACKWARD",
	"wms.pallets-value": "BACKWARD", "stock.adjustments-value": "BACKWARD",
}

// Schema ids production names (the tickets' anchors).
const (
	idOrdersV1    = 1
	idOrdersV2    = 5
	idOrdersV3    = 11
	idOrdersV4    = 18
	idRefundsV1   = 2
	idRefundsV2   = 14
	idRefundsV3   = 26
	idPaymentsV1  = 3
	idPaymentsV2  = 9
	idPaymentsV3  = 19
	idPaymentsV4  = 29
	idInventoryV1 = 7
	idShipmentsV1 = 12
	idShipmentsV2 = 23
	idInventoryV2 = 30
	idShipmentsV3 = 33
	idPilot       = 41
)

const shipmentsV1 = `{"type":"record","name":"ShipmentEvent","namespace":"wms.shipments","doc":"A shipment's status change at a warehouse.","fields":[
{"name":"shipment_id","type":"string"},
{"name":"order_id","type":"string","doc":"The marketplace order the shipment fulfils."},
{"name":"warehouse","type":"string","doc":"Warehouse id (MAN1, BHX1, ...)."},
{"name":"status","type":{"type":"enum","name":"ShipmentStatus","symbols":["CREATED","PICKED","DISPATCHED","DELIVERED"]}},
{"name":"carrier","type":"string"},
{"name":"weight","type":"int","doc":"parcel weight in grams"},
{"name":"event_seq","type":"int","doc":"1-based sequence of this shipment's events."},
{"name":"occurred_at","type":{"type":"long","logicalType":"timestamp-millis"}}]}`

const shipmentsV2 = `{"type":"record","name":"ShipmentEvent","namespace":"wms.shipments","doc":"A shipment's status change at a warehouse.","fields":[
{"name":"shipment_id","type":"string"},
{"name":"order_id","type":"string","doc":"The marketplace order the shipment fulfils."},
{"name":"warehouse","type":"string","doc":"Warehouse id (MAN1, BHX1, ...)."},
{"name":"status","type":{"type":"enum","name":"ShipmentStatus","symbols":["CREATED","PICKED","DISPATCHED","DELIVERED"]}},
{"name":"carrier","type":"string"},
{"name":"weight","type":"int","doc":"Deprecated: always 0 from this version on. Use measured."},
{"name":"event_seq","type":"int","doc":"1-based sequence of this shipment's events."},
{"name":"occurred_at","type":{"type":"long","logicalType":"timestamp-millis"}},
{"name":"measured","type":["null",{"type":"record","name":"Measured","doc":"The parcel's weight as the warehouse's scales report it.","fields":[
{"name":"value","type":"double"},
{"name":"unit","type":{"type":"enum","name":"WeightUnit","symbols":["G","KG"]},"doc":"The unit of value, as the scales are set up at the warehouse."}]}],"default":null}]}`

const shipmentsV3 = `{"type":"record","name":"ShipmentEvent","namespace":"wms.shipments","doc":"A shipment's status change at a warehouse.","fields":[
{"name":"shipment_id","type":"string"},
{"name":"order_id","type":"string","doc":"The marketplace order the shipment fulfils."},
{"name":"warehouse","type":"string","doc":"Warehouse id (MAN1, BHX1, ...)."},
{"name":"status","type":{"type":"enum","name":"ShipmentStatus","symbols":["CREATED","PICKED","DISPATCHED","DELIVERED"]}},
{"name":"carrier","type":"string"},
{"name":"weight","type":"int","doc":"Deprecated: always 0 from v2 on. Use measured."},
{"name":"event_seq","type":"int","doc":"1-based sequence of this shipment's events."},
{"name":"occurred_at","type":{"type":"long","logicalType":"timestamp-millis"}},
{"name":"measured","type":["null",{"type":"record","name":"Measured","doc":"The parcel's weight as the warehouse's scales report it.","fields":[
{"name":"value","type":"double"},
{"name":"unit","type":{"type":"enum","name":"WeightUnit","symbols":["G","KG"]},"doc":"The unit of value, as the scales are set up at the warehouse."}]}],"default":null},
{"name":"service_level","type":["null","string"],"default":null}]}`

const inventoryV1 = `{"type":"record","name":"StockLevel","namespace":"stock.levels","doc":"The current stock level of a SKU at a warehouse. Key: <stock code>:<sku>. A null value withdraws the SKU from the warehouse.","fields":[
{"name":"sku","type":"string"},
{"name":"stock_code","type":"string"},
{"name":"on_hand","type":"int"},
{"name":"as_of","type":{"type":"long","logicalType":"timestamp-millis"},"doc":"When the level was counted."}]}`

const inventoryV2 = `{"type":"record","name":"StockLevel","namespace":"stock.levels","doc":"The current stock level of a SKU at a warehouse. Key: <stock code>:<sku>. A null value withdraws the SKU from the warehouse.","fields":[
{"name":"sku","type":"string"},
{"name":"stock_code","type":"string"},
{"name":"on_hand","type":"int"},
{"name":"as_of","type":{"type":"long","logicalType":"timestamp-millis"},"doc":"When the level was counted."},
{"name":"reserved","type":"int","default":0,"doc":"Units held for open orders."}]}`

// otherTeamSchema is version v of a subject we never consume: a record that gains an optional
// field per version.
func otherTeamSchema(subject string, v int) string {
	team, rest, _ := strings.Cut(subject, ".")
	name := strings.NewReplacer("-value", "", "-", "_", ".", "_").Replace(rest)
	recName := strings.ToUpper(name[:1]) + name[1:]
	fields := []string{
		`{"name":"id","type":"string"}`,
		`{"name":"occurred_at","type":{"type":"long","logicalType":"timestamp-millis"}}`,
	}
	extra := map[string][]string{
		"search":    {"query", "locale", "results", "session_id", "experiment"},
		"marketing": {"campaign", "channel", "audience", "creative", "budget_minor"},
		"loyalty":   {"member_id", "points", "tier", "reason"},
		"wms":       {"pallet_id", "location"},
		"stock":     {"reason", "adjusted_by", "note"},
	}[team]
	for i := 0; i < v-1 && i < len(extra); i++ {
		fields = append(fields, fmt.Sprintf(`{"name":%q,"type":["null","string"],"default":null}`, extra[i]))
	}
	return fmt.Sprintf(`{"type":"record","name":%q,"namespace":%q,"fields":[%s]}`, recName, team+"."+name, strings.Join(fields, ","))
}

// ownedSchema reads schemas/<subject>/vN.avsc of the repository.
func ownedSchema(schemasDir, subject string, v int) (string, error) {
	data, err := os.ReadFile(filepath.Join(schemasDir, subject, fmt.Sprintf("v%d.avsc", v)))
	return string(data), err
}

// pilotSchema is checkout's own copy of orders.v2-value v4 whose FulfilmentChannel has one symbol
// more.
func pilotSchema(v4 string) (string, error) {
	var doc map[string]any
	if err := json.Unmarshal([]byte(v4), &doc); err != nil {
		return "", err
	}
	doc["doc"] = "Orders from the tills of checkout's courier partner trial (store 214)."
	for _, f := range doc["fields"].([]any) {
		fm := f.(map[string]any)
		if fm["name"] == "fulfilment" {
			t := fm["type"].(map[string]any)
			t["symbols"] = append(t["symbols"].([]any), "PARTNER_COURIER")
		}
	}
	out, err := json.Marshal(doc)
	return string(out), err
}

// buildRegistry returns every registration in id order and the parsed writer schema of each id.
func buildRegistry(schemasDir string) ([]registration, map[int]avro.Schema, error) {
	var out []registration
	parsed := map[int]avro.Schema{}
	for i, r := range registrationOrder {
		id := i + 1
		var text string
		var err error
		switch r.subject {
		case "orders.v2-value", "refunds.v1-value", "payments.v1-value":
			text, err = ownedSchema(schemasDir, r.subject, r.version)
		case "orders.v2-pilot-value":
			var v4 string
			if v4, err = ownedSchema(schemasDir, "orders.v2-value", 4); err == nil {
				text, err = pilotSchema(v4)
			}
		case "shipments.v1-value":
			text = []string{shipmentsV1, shipmentsV2, shipmentsV3}[r.version-1]
		case "inventory.state-value":
			text = []string{inventoryV1, inventoryV2}[r.version-1]
		default:
			text = otherTeamSchema(r.subject, r.version)
		}
		if err != nil {
			return nil, nil, fmt.Errorf("%s v%d: %w", r.subject, r.version, err)
		}
		s, err := avro.ParseWithCache(text, "", &avro.SchemaCache{})
		if err != nil {
			return nil, nil, fmt.Errorf("%s v%d: %w", r.subject, r.version, err)
		}
		parsed[id] = s
		out = append(out, registration{id: id, subject: r.subject, version: r.version, schema: text})
	}
	return out, parsed, nil
}

// writeRegistry adds the registry operations to the bundle: each registration in order, the
// subject's compatibility set right after its first version, and one soft delete.
func writeRegistry(b *bundle.Writer, regs []registration, m *bundle.Manifest) {
	first := map[string]bool{}
	for _, r := range regs {
		b.JSON('R', bundle.RegOp{Op: "register", Subject: r.subject, Schema: r.schema, ID: r.id})
		m.Subjects[r.subject] = append(m.Subjects[r.subject], r.id)
		if !first[r.subject] {
			first[r.subject] = true
			if c := compat[r.subject]; c != "" {
				b.JSON('R', bundle.RegOp{Op: "config", Subject: r.subject, Compat: c})
			}
		}
	}
	b.JSON('R', bundle.RegOp{Op: "softdelete", Subject: "marketing.clicks-value", Version: 2})
	ids := m.Subjects["marketing.clicks-value"]
	m.Subjects["marketing.clicks-value"] = append(append([]int{}, ids[:1]...), ids[2:]...)
	m.Schemas = len(regs)
}
