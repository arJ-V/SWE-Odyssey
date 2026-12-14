package api

import (
	"strings"
	"testing"
	"time"

	"google.golang.org/protobuf/types/known/fieldmaskpb"
)

func TestMaskColumns(t *testing.T) {
	cols, err := maskColumns(&fieldmaskpb.FieldMask{Paths: []string{"url", "disabled"}}, endpointPaths)
	if err != nil || strings.Join(cols, ",") != "url,disabled" {
		t.Fatalf("columns %v, %v", cols, err)
	}
	if _, err := maskColumns(&fieldmaskpb.FieldMask{Paths: []string{"secret"}}, endpointPaths); err == nil {
		t.Fatal("a path the rpc does not map was accepted")
	}
	if _, err := maskColumns(nil, endpointPaths); err == nil {
		t.Fatal("an update without a mask was accepted")
	}
}

func TestMasked(t *testing.T) {
	m := &fieldmaskpb.FieldMask{Paths: []string{"description"}}
	if !masked(m, "description") || masked(m, "paused") {
		t.Fatal("masked reports the mask's paths only")
	}
}

func TestPage(t *testing.T) {
	for _, c := range []struct {
		in   int32
		want int
	}{{0, 50}, {-3, 50}, {10, 10}, {500, 500}, {501, 500}} {
		if got, _ := page(c.in, "tok"); got != c.want {
			t.Errorf("page(%d) = %d, want %d", c.in, got, c.want)
		}
	}
	if seqToken("123") != 123 || seqToken("x") != 0 {
		t.Fatal("seq tokens")
	}
}

func TestNewIDAndTimestamps(t *testing.T) {
	id := newID("ep_")
	if !strings.HasPrefix(id, "ep_") || len(id) != 3+24 || id == newID("ep_") {
		t.Fatalf("id %q", id)
	}
	if ts(time.Time{}) != nil {
		t.Fatal("a zero time is no timestamp")
	}
	at := time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC)
	if !ts(at).AsTime().Equal(at) {
		t.Fatal("timestamp round trip")
	}
}
