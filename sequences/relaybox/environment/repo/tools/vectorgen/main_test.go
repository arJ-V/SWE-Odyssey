package main

import (
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestTheShippedVectorsReproduce(t *testing.T) {
	_, file, _, _ := runtime.Caller(0)
	if err := check(filepath.Join(filepath.Dir(file), "..", "..", "sdk", "go", "relaysig", "testdata", "vectors.json")); err != nil {
		t.Fatal(err)
	}
}

func TestNewVectorWithHeadersAndTwoSecrets(t *testing.T) {
	v, err := make1(Vector{Name: "x", Secrets: []string{"whsec_a", "whsec_b"}, DeliveryID: "dlv_1", T: 1772442000,
		Headers: []Header{{Name: "X-Region", Value: " eu "}, {Name: "X-Account", Value: "42"}}, Body: "{}"})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(v.Canonical, "\nx-account:42\nx-region:eu\n\n") {
		t.Fatalf("header lines sorted, lower-cased, trimmed: %q", v.Canonical)
	}
	if len(v.Signatures) != 2 || v.Signature != v.Signatures[0] || v.Secret != "whsec_a" {
		t.Fatalf("signatures %+v", v)
	}
	if _, err := make1(Vector{Name: "y", Secret: "s", DeliveryID: "d", T: 1, Headers: []Header{{Name: "User-Agent", Value: "x"}}}); err == nil {
		t.Fatal("a reserved header was signed")
	}
}
