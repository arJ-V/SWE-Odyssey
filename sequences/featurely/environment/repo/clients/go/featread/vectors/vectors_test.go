package vectors

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"

	"featurely/clients/go/featread/keys"
)

func run(t *testing.T, request string) map[string]any {
	t.Helper()
	var out bytes.Buffer
	if err := Run(strings.NewReader(request), &out); err != nil {
		t.Fatal(err)
	}
	var answer map[string]any
	if err := json.Unmarshal(out.Bytes(), &answer); err != nil {
		t.Fatalf("%v: %s", err, out.String())
	}
	return answer
}

func TestAnswerShape(t *testing.T) {
	answer := run(t, `{
	  "vectors": {
	    "online_key": [{"view": "test_core", "entity": "d_0001", "version": 1, "key": "?"}],
	    "bucket_key": [{"view": "test_depot", "entity": "z_test_01", "key": "?"}],
	    "decode_key": [{"key": "fl:_sys:cursor:orders"}, {"key": "nope"}, {"key": "fl:test_core:d_0001:2"}],
	    "slot": [{"ref": "test_visits_30d@1"}, {"ref": "unknown@1"}],
	    "codec": [{"dtype": "int", "value": 12, "hex": "49000000000000000c"},
	              {"dtype": "float64", "value": 4150.0, "hex": "4640b0360000000000"},
	              {"dtype": "int", "value": null, "hex": "4e"},
	              {"dtype": "decimal", "value": 1, "hex": "4e"}]
	  },
	  "slots": {"test_visits_30d@1": {"name": "test_visits_30d", "version": 1, "view": "test_core", "mode": "batch", "online": true, "inputs": []},
	            "test_offline@1": {"name": "test_offline", "version": 1, "view": "test_core", "mode": "batch", "online": false}},
	  "keys": {"test_pickups_today@1": {"view": "test_depot", "version": 1, "mode": "streaming"}},
	  "probe_ids": ["z_test_01", "a*b"],
	  "decode": ["fl:st:test_depot:a*b"]
	}`)
	if answer["reader"] != "go" || answer["key_format"] != float64(keys.KeyFormat) {
		t.Fatal(answer)
	}
	v := answer["vectors"].(map[string]any)
	if v["online_key"].([]any)[0] != keys.OnlineKey("test_core", "d_0001", 1) {
		t.Fatal(v["online_key"])
	}
	if v["bucket_key"].([]any)[0] != keys.BucketKey("test_depot", "z_test_01", 1) {
		t.Fatal(v["bucket_key"])
	}
	decoded := v["decode_key"].([]any)
	sys := decoded[0].(map[string]any)
	if sys["kind"] != "system" || sys["view"] != nil || sys["entity"] != nil || sys["version"] != nil {
		t.Fatal(sys)
	}
	if decoded[1] != nil {
		t.Fatal("not a store key decodes to null:", decoded[1])
	}
	slots := v["slot"].([]any)
	if slots[0] == nil || slots[1] != nil {
		t.Fatal(slots)
	}
	codecs := v["codec"].([]any)
	if c := codecs[0].(map[string]any); c["hex"] != "49000000000000000c" || c["decoded"] != float64(12) {
		t.Fatal(c)
	}
	if c := codecs[1].(map[string]any); c["hex"] != "4640b0360000000000" || c["decoded"] != 4150.0 {
		t.Fatal(c)
	}
	if c := codecs[2].(map[string]any); c["hex"] != "4e" || c["decoded"] != nil {
		t.Fatal(c)
	}
	if c := codecs[3].(map[string]any); !strings.Contains(c["error"].(string), "decimal") {
		t.Fatal(c)
	}
	all := answer["slots"].(map[string]any)
	if all["test_offline@1"] != nil || all["test_visits_30d@1"] == nil {
		t.Fatal(all)
	}
	built := answer["keys"].(map[string]any)["test_pickups_today@1"].(map[string]any)
	if built["a*b"] != keys.BucketKey("test_depot", "a*b", 1) {
		t.Fatal(built)
	}
	if d := answer["decode"].([]any)[0].(map[string]any); d["entity"] != "a*b" || d["kind"] != "counters" {
		t.Fatal(d)
	}
}

func TestFloatsReadBackAsFloats(t *testing.T) {
	var out bytes.Buffer
	err := Run(strings.NewReader(`{"vectors": {"codec": [{"dtype": "float64", "value": 4150.0, "hex": "4640b0360000000000"}]}}`), &out)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(out.String(), `"decoded":4150.0`) {
		t.Fatal(out.String())
	}
}

func TestBadRequest(t *testing.T) {
	if err := Run(strings.NewReader("{"), &bytes.Buffer{}); err == nil {
		t.Fatal("not JSON")
	}
}
