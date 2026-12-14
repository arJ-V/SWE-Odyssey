package console

import (
	"encoding/base64"
	"reflect"
	"strings"
	"testing"
)

func TestNormalizeScopesSortsAndDeduplicates(t *testing.T) {
	got, err := normalizeScopes([]string{" events:write", "deliveries:read", "events:write", ""})
	if err != nil {
		t.Fatal(err)
	}
	if want := []string{"deliveries:read", "events:write"}; !reflect.DeepEqual(got, want) {
		t.Fatalf("got %v, want %v", got, want)
	}
}

func TestNormalizeScopesRefusesUnknownAndEmpty(t *testing.T) {
	if _, err := normalizeScopes([]string{"events:write", "events:wirte"}); err == nil ||
		!strings.Contains(err.Error(), "events:wirte") {
		t.Errorf("an unknown scope: %v", err)
	}
	if _, err := normalizeScopes([]string{" ", ""}); err == nil {
		t.Error("a key without scopes was accepted")
	}
}

func TestDiffScopes(t *testing.T) {
	added, removed := diffScopes([]string{"a:read", "b:write", "c:read"}, []string{"b:write", "d:write", "a:read"})
	if !reflect.DeepEqual(added, []string{"d:write"}) || !reflect.DeepEqual(removed, []string{"c:read"}) {
		t.Fatalf("added %v removed %v", added, removed)
	}
	added, removed = diffScopes([]string{"a:read"}, []string{"a:read"})
	if len(added)+len(removed) != 0 {
		t.Fatalf("no change reported as %v %v", added, removed)
	}
}

func TestKeySecretFormat(t *testing.T) {
	a, b := NewKeySecret(), NewKeySecret()
	if a == b {
		t.Fatal("two secrets are equal")
	}
	if !strings.HasPrefix(a, SecretPrefix) {
		t.Fatalf("secret %q lacks %s", a, SecretPrefix)
	}
	raw, err := base64.RawURLEncoding.DecodeString(strings.TrimPrefix(a, SecretPrefix))
	if err != nil || len(raw) != 32 {
		t.Fatalf("secret body: %d bytes, %v", len(raw), err)
	}
}

func TestKeyIDFormat(t *testing.T) {
	id := newKeyID()
	if !strings.HasPrefix(id, "key-") || len(id) != len("key-")+12 {
		t.Fatalf("key id %q", id)
	}
}

func TestKeyNameDefaults(t *testing.T) {
	cases := []struct {
		spec KeySpec
		want string
	}{
		{KeySpec{Name: " ingest "}, "ingest"},
		{KeySpec{TenantID: "t-acme", Scopes: []string{"events:write"}}, "t-acme events:write"},
		{KeySpec{Scopes: []string{"tenants:admin"}}, "platform tenants:admin"},
		{KeySpec{TenantID: "t-acme"}, "t-acme"},
	}
	for _, c := range cases {
		if got := keyName(c.spec); got != c.want {
			t.Errorf("keyName(%+v) = %q, want %q", c.spec, got, c.want)
		}
	}
}
