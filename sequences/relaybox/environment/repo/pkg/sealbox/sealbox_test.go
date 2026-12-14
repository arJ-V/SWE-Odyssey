package sealbox

import (
	"bytes"
	"encoding/hex"
	"strings"
	"testing"
)

func key(b byte) []byte { return bytes.Repeat([]byte{b}, 32) }

func TestSealOpenRoundTrip(t *testing.T) {
	sealed, err := Seal(key(1), "endpoints", "t-acme", "ep-1", []byte("whsec_secret"))
	if err != nil {
		t.Fatal(err)
	}
	if bytes.Contains(sealed, []byte("whsec_secret")) {
		t.Fatal("the plaintext is visible in the sealed value")
	}
	plain, err := Open(key(1), "endpoints", "t-acme", "ep-1", sealed)
	if err != nil || string(plain) != "whsec_secret" {
		t.Fatalf("open: %q, %v", plain, err)
	}
}

func TestSealIsRandomised(t *testing.T) {
	a, _ := Seal(key(1), "endpoints", "t", "r", []byte("x"))
	b, _ := Seal(key(1), "endpoints", "t", "r", []byte("x"))
	if bytes.Equal(a, b) {
		t.Fatal("two seals of the same value are equal: the nonce is not random")
	}
}

func TestOpenRefusesAnotherRowOrKey(t *testing.T) {
	sealed, _ := Seal(key(1), "endpoints", "t-acme", "ep-1", []byte("v"))
	cases := map[string]func() ([]byte, error){
		"another row":    func() ([]byte, error) { return Open(key(1), "endpoints", "t-acme", "ep-2", sealed) },
		"another tenant": func() ([]byte, error) { return Open(key(1), "endpoints", "t-other", "ep-1", sealed) },
		"another table":  func() ([]byte, error) { return Open(key(1), "audit_sinks", "t-acme", "ep-1", sealed) },
		"another key":    func() ([]byte, error) { return Open(key(2), "endpoints", "t-acme", "ep-1", sealed) },
	}
	for name, open := range cases {
		if _, err := open(); err == nil {
			t.Errorf("%s: opened", name)
		}
	}
	tampered := append([]byte(nil), sealed...)
	tampered[len(tampered)-1] ^= 1
	if _, err := Open(key(1), "endpoints", "t-acme", "ep-1", tampered); err == nil {
		t.Error("a tampered value opened")
	}
	if _, err := Open(key(1), "endpoints", "t-acme", "ep-1", sealed[:3]); err == nil {
		t.Error("a truncated value opened")
	}
}

func TestAD(t *testing.T) {
	if got := string(AD("endpoints", "t-acme", "ep-1")); got != "endpoints/t-acme/ep-1" {
		t.Fatalf("AD %q", got)
	}
}

func TestKeyFromEnvironment(t *testing.T) {
	t.Setenv(KeyEnv, strings.Repeat("0f", 32))
	k, err := Key()
	if err != nil || hex.EncodeToString(k) != strings.Repeat("0f", 32) {
		t.Fatalf("key %x, %v", k, err)
	}
	for _, bad := range []string{"", "zz", strings.Repeat("0f", 31), strings.Repeat("0f", 33)} {
		t.Setenv(KeyEnv, bad)
		if _, err := Key(); err == nil {
			t.Errorf("%q accepted as a key", bad)
		}
	}
}
