package console

import (
	"reflect"
	"testing"
)

func TestContactKinds(t *testing.T) {
	for _, k := range []string{"billing", "security", "technical"} {
		if !validContactKind(k) {
			t.Errorf("%s refused", k)
		}
	}
	for _, k := range []string{"", "sales", "Billing"} {
		if validContactKind(k) {
			t.Errorf("%q accepted", k)
		}
	}
}

func TestChangedKeysSorted(t *testing.T) {
	c := Change{Data: map[string]any{"weight": 4, "note": "x", "max_in_flight": 500}}
	if got := c.ChangedKeys(); !reflect.DeepEqual(got, []string{"max_in_flight", "note", "weight"}) {
		t.Fatalf("got %v", got)
	}
}
