package signing

import (
	"encoding/json"
	"os"
	"testing"
)

// The shared test vectors: what the SDK verifies, this package must produce.
type vector struct {
	Name       string `json:"name"`
	Secret     string `json:"secret"`
	DeliveryID string `json:"delivery_id"`
	T          int64  `json:"t"`
	Headers    []struct {
		Name  string `json:"name"`
		Value string `json:"value"`
	} `json:"headers"`
	Body      string `json:"body"`
	Canonical string `json:"canonical"`
	Signature string `json:"signature"`
}

func TestVectors(t *testing.T) {
	raw, err := os.ReadFile("../../sdk/go/relaysig/testdata/vectors.json")
	if err != nil {
		t.Fatal(err)
	}
	var file struct {
		Vectors []vector `json:"vectors"`
	}
	if err := json.Unmarshal(raw, &file); err != nil {
		t.Fatal(err)
	}
	if len(file.Vectors) == 0 {
		t.Fatal("no vectors")
	}
	for _, v := range file.Vectors {
		canonical := Canonical(v.DeliveryID, v.T, []byte(v.Body))
		if canonical != v.Canonical {
			t.Errorf("vector %q: canonical string %q, want %q", v.Name, canonical, v.Canonical)
			continue
		}
		if got := Sign(v.Secret, canonical); got != v.Signature {
			t.Errorf("vector %q: signature %s, want %s", v.Name, got, v.Signature)
		}
	}
}
