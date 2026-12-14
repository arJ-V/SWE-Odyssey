package natsx

import (
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func repoFile(t *testing.T, rel string) string {
	t.Helper()
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "..", "..", rel)
}

func TestTheShippedStreamsLoad(t *testing.T) {
	f, err := LoadStreams(repoFile(t, "deploy/nats/streams.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	names := f.Names()
	if len(names) == 0 {
		t.Fatal("no streams")
	}
	for i := 1; i < len(names); i++ {
		if names[i-1] >= names[i] {
			t.Fatalf("names not sorted and unique: %v", names)
		}
	}
}

func TestTheLockWasNotEditedByHand(t *testing.T) {
	lock, err := os.ReadFile(repoFile(t, "deploy/nats/streams.lock"))
	if err != nil {
		t.Fatal(err)
	}
	if got, want := RecordedLockSum(string(lock)), LockSum(string(lock)); got != want {
		t.Fatalf("streams.lock records %s but its lines sum to %s: run relayctl nats lock", got, want)
	}
}

func TestLockSumIsStable(t *testing.T) {
	a := LockSum("streams:\n  - name: A\n# sum\n")
	if a != LockSum("streams:\n  - name: A\n# sum\n") {
		t.Fatal("the same text gave two sums")
	}
	if a == LockSum("streams:\n  - name: B\n# sum\n") {
		t.Fatal("different streams gave one sum")
	}
}

func TestSubjects(t *testing.T) {
	if DeliverSubject("t-acme") != "relay.deliver.t-acme" || ChangeSubject("subscription.updated") != "relay.changes.subscription.updated" {
		t.Fatal("subjects")
	}
	if !strings.HasPrefix(LockHeader, "# ") {
		t.Fatal("the lock header is a comment")
	}
}
