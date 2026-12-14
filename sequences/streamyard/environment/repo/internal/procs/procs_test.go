package procs_test

// What every process takes from its entry in deploy/services.yaml.

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"streamyard/internal/procs"
	"streamyard/pkg/topics"
)

func TestTopicsAndGroupComeFromTheServiceEntry(t *testing.T) {
	app := &procs.App{Name: "sy-payments", Service: topics.ServiceSpec{Name: "sy-payments", Group: "payments-sink",
		Topics: []string{"payments.v1"}, DLQ: true}}
	if app.Group() != "payments-sink" || strings.Join(app.Topics(), ",") != "payments.v1" {
		t.Fatalf("group %q topics %v", app.Group(), app.Topics())
	}
}

// A process without a consumer group (sy-api, or a service missing from deploy/services.yaml)
// cannot dead-letter: asking for its writer is an error, not a writer to dlq. with no group.
func TestDeadLettersNeedAGroup(t *testing.T) {
	app := &procs.App{Name: "sy-api"}
	w, err := app.DeadLetters()
	if err == nil || w != nil {
		t.Fatalf("writer %v, error %v", w, err)
	}
	if !strings.Contains(err.Error(), "sy-api has no consumer group in deploy/services.yaml") {
		t.Fatalf("%v", err)
	}
}

// Every service the repository runs has a command under cmd/ of the same name; a consumer has a
// group, and only a consumer with a group can dead-letter.
func TestEveryServiceEntryIsRunnable(t *testing.T) {
	svcs, err := topics.LoadServices("../..")
	if err != nil {
		t.Fatal(err)
	}
	for _, svc := range svcs.Services {
		if _, err := os.Stat(filepath.Join("../..", "cmd", svc.Cmd, "main.go")); err != nil {
			t.Errorf("%s: no cmd/%s/main.go", svc.Name, svc.Cmd)
		}
		if svc.Cmd != svc.Name {
			t.Errorf("%s runs cmd %s: the process names itself after its command (procs.Main)", svc.Name, svc.Cmd)
		}
		if svc.DLQ && svc.Group == "" {
			t.Errorf("%s dead-letters without a consumer group", svc.Name)
		}
		if (len(svc.Topics) > 0 || svc.TopicsFrom != "") && svc.Group == "" {
			t.Errorf("%s consumes without a group", svc.Name)
		}
	}
}
