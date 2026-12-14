package protolint

import (
	"path/filepath"
	"runtime"
	"testing"
)

func root(t *testing.T) string {
	t.Helper()
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "..", "..")
}

func TestTheAPIMatchesItsLock(t *testing.T) {
	api, err := Load(root(t))
	if err != nil {
		t.Fatal(err)
	}
	lock, err := ReadLock(filepath.Join(root(t), "api", "proto.lock"))
	if err != nil {
		t.Fatal(err)
	}
	if findings := Compare(lock, api); len(findings) != 0 {
		t.Fatalf("the API breaks its lock: %v", findings)
	}
}

func TestLockOfIsDeterministic(t *testing.T) {
	api, err := Load(root(t))
	if err != nil {
		t.Fatal(err)
	}
	a, b := LockOf(api), LockOf(api)
	if len(a.Messages) == 0 || len(a.Services) == 0 {
		t.Fatal("an empty lock")
	}
	if len(a.Messages) != len(b.Messages) {
		t.Fatal("two locks of the same API differ")
	}
}

func TestSecretsAreFound(t *testing.T) {
	api, err := Load(root(t))
	if err != nil {
		t.Fatal(err)
	}
	for _, m := range []string{"relay.v1.CreateEndpointResponse", "relay.v1.CreatedKey", "relay.v1.CreatedSink"} {
		if !api.HasSecret(m) {
			t.Errorf("%s holds a secret field", m)
		}
	}
	if api.HasSecret("relay.v1.Endpoint") {
		t.Error("a read message holds no secret")
	}
}

func TestShortName(t *testing.T) {
	if ShortName("relay.v1.Events") != "Events" || ShortName("Events") != "Events" {
		t.Fatal("short names")
	}
}
