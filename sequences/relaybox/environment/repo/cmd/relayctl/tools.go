package main

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"

	"gopkg.in/yaml.v3"

	"relaybox.invalid/relay/pkg/natsx"
)

// cmdMockReceiver scripts and reads the development receiver (docs/runbooks/local-receivers.md).
func cmdMockReceiver(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	switch args[0] {
	case "script":
		fs := flag.NewFlagSet("mock-receiver script", flag.ContinueOnError)
		eventType := fs.String("event-type", "", "only requests of this event type")
		statuses := fs.String("status", "", "answers to use once each, in order: 503,503,429")
		then := fs.Int("then", 200, "the answer after them")
		retryAfter := fs.String("retry-after", "", "Retry-After on the scripted answers (seconds or an HTTP date)")
		delay := fs.String("delay", "", "wait this long before answering (e.g. 1s, 6s)")
		drop := fs.Bool("drop", false, "drop the connection instead of answering, for the scripted answers")
		raw := fs.String("responses", "", `the answers as JSON: [{"status": 503, "retry_after": "900"}, {"drop": true}]`)
		if len(args) < 2 {
			return errUsage
		}
		if err := fs.Parse(args[2:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		type answer struct {
			Status     int    `json:"status,omitempty"`
			RetryAfter string `json:"retry_after,omitempty"`
			Delay      string `json:"delay,omitempty"`
			Drop       bool   `json:"drop,omitempty"`
		}
		var responses []answer
		if *raw != "" {
			if err := json.Unmarshal([]byte(*raw), &responses); err != nil {
				return fmt.Errorf("--responses: %w", err)
			}
		}
		for _, s := range strings.Split(*statuses, ",") {
			if s = strings.TrimSpace(s); s == "" {
				continue
			}
			code, err := strconv.Atoi(s)
			if err != nil {
				return fmt.Errorf("--status %q", s)
			}
			responses = append(responses, answer{Status: code, RetryAfter: *retryAfter, Delay: *delay, Drop: *drop})
		}
		thenAnswer := answer{Status: *then}
		if len(responses) == 0 {
			thenAnswer = answer{Status: *then, RetryAfter: *retryAfter, Delay: *delay, Drop: *drop}
		}
		body, _ := json.Marshal(map[string]any{"endpoint": args[1], "event_type": *eventType,
			"responses": responses, "then": thenAnswer})
		return receiverPost(ctx, "/scripts", body)
	case "requests":
		fs := flag.NewFlagSet("mock-receiver requests", flag.ContinueOnError)
		since := fs.Int64("since", 0, "only requests after this seq")
		asJSON := fs.Bool("json", false, "print the requests as JSON, headers and bodies included")
		endpoint := ""
		rest := args[1:]
		if len(rest) > 0 && !strings.HasPrefix(rest[0], "-") {
			endpoint, rest = rest[0], rest[1:]
		}
		if err := fs.Parse(rest); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		reqs, err := receiverRequests(ctx, endpoint, *since)
		if err != nil {
			return err
		}
		if *asJSON {
			enc := json.NewEncoder(os.Stdout)
			enc.SetIndent("", " ")
			return enc.Encode(reqs)
		}
		for _, r := range reqs {
			answered := strconv.Itoa(r.Status)
			if r.Dropped {
				answered = "dropped"
			}
			fmt.Printf("%6d %-24s %-22s attempt %-2d %-7s %s %s\n", r.Seq, r.Endpoint, r.EventType, r.Attempt, answered,
				r.Delivery, r.At)
		}
		return nil
	case "clear":
		body := []byte("{}")
		if len(args) == 2 {
			body, _ = json.Marshal(map[string]string{"endpoint": args[1]})
		}
		return receiverPost(ctx, "/clear", body)
	}
	return errUsage
}

func receiverPost(ctx context.Context, path string, body []byte) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, receiverControl()+path, bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return fmt.Errorf("the development receiver (relay-mockrx) does not answer: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("the receiver answered %s", resp.Status)
	}
	fmt.Println("ok")
	return nil
}

// cmdOps lists or applies the ops ledger (deploy/ops, ADR 0009).
func cmdOps(ctx context.Context, args []string) error {
	if len(args) != 1 {
		return errUsage
	}
	repo, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	t := &target{repo: repo, pool: pool}
	defer t.close()
	switch args[0] {
	case "list":
		// The whole ledger of this system (steps pruned from the tree included), then the tree's
		// steps it has not applied yet.
		steps, err := opsSteps(repo)
		if err != nil {
			return err
		}
		entries, err := ledger(ctx, pool)
		if err != nil {
			return err
		}
		applied := map[string]bool{}
		for _, e := range entries {
			applied[e.Step] = true
			fmt.Printf("%s_%-36s %-20s applied %s by %s\n      %s\n", e.Step, e.Name, e.Kind,
				e.AppliedAt.UTC().Format("2006-01-02"), e.AppliedBy, e.Description)
		}
		for _, s := range steps {
			if !applied[s.Number] {
				fmt.Printf("%s_%-36s %-20s pending\n      %s\n", s.Number, s.Name, s.Kind, s.Description)
			}
		}
		if err := checkNumbers(steps, entries); err != nil {
			fmt.Printf("deploy would refuse: %v\n", err)
		}
		return nil
	case "run":
		if t.nc, err = natsx.Connect("relayctl ops"); err != nil {
			return err
		}
		if t.js, err = natsx.JetStream(t.nc); err != nil {
			return err
		}
		return runComponent(ctx, t, "ops")
	}
	return errUsage
}

// cmdDev loads the development data of db/seed/dev: a tenant and two endpoints on the development
// receiver, to try things with. Never part of a release.
func cmdDev(ctx context.Context, args []string) error {
	if len(args) != 1 || args[0] != "seed" {
		return errUsage
	}
	repo, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	defer pool.Close()
	return loadSeedDir(ctx, pool, filepath.Join(repo, "db", "seed", "dev"))
}

// cmdNATS inspects the JetStream streams.
func cmdNATS(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	repo, err := repoRoot("")
	if err != nil {
		return err
	}
	loadEnv(repo)
	yamlPath := filepath.Join(repo, "deploy", "nats", "streams.yaml")
	lockPath := filepath.Join(repo, "deploy", "nats", "streams.lock")
	switch {
	case args[0] == "lock" && len(args) == 1:
		return writeStreamsLock(repo, yamlPath, lockPath)
	case args[0] == "streams" && len(args) == 1, args[0] == "rm-stream" && len(args) == 2:
	default:
		return errUsage
	}
	nc, err := natsx.Connect("relayctl nats")
	if err != nil {
		return err
	}
	defer nc.Close()
	js, err := natsx.JetStream(nc)
	if err != nil {
		return err
	}
	if args[0] == "rm-stream" {
		deleted, err := natsx.DeleteStream(ctx, js, args[1])
		if err != nil {
			return err
		}
		if !deleted {
			return fmt.Errorf("no stream %s", args[1])
		}
		fmt.Printf("stream %s deleted\n", args[1])
		return nil
	}
	declared, locked := map[string]bool{}, map[string]bool{}
	if f, err := natsx.LoadStreams(yamlPath); err == nil {
		for _, n := range f.Names() {
			declared[n] = true
		}
	}
	if f, err := natsx.LoadStreams(lockPath); err == nil {
		for _, n := range f.Names() {
			locked[n] = true
		}
	}
	live, err := natsx.LiveStreams(ctx, js)
	if err != nil {
		return err
	}
	for _, s := range live {
		fmt.Printf("%-10s subjects %-24s %-9s messages %-6d consumers %-3d streams.yaml %-5v streams.lock %v\n",
			s.Config.Name, strings.Join(s.Config.Subjects, ","), s.Config.Retention, s.State.Msgs, s.State.Consumers,
			declared[s.Config.Name], locked[s.Config.Name])
	}
	return nil
}

// writeStreamsLock records the streams this release ships. A stream that left streams.yaml stays
// in the lock until an ops step deletes it (C9). It starts from the lock as last written, so it
// refuses a lock that was edited by hand (its recorded sum differs) or is missing.
func writeStreamsLock(repo, yamlPath, lockPath string) error {
	declared, err := natsx.LoadStreams(yamlPath)
	if err != nil {
		return err
	}
	previous, err := os.ReadFile(lockPath)
	if err != nil {
		return fmt.Errorf("deploy/nats/streams.lock: %w; restore it (git checkout -- deploy/nats/streams.lock) and run relayctl nats lock again", err)
	}
	if natsx.RecordedLockSum(string(previous)) != natsx.LockSum(string(previous)) {
		return fmt.Errorf("deploy/nats/streams.lock was edited by hand (its sum does not match its content): " +
			"restore it (git checkout -- deploy/nats/streams.lock) and run relayctl nats lock again")
	}
	deleting := map[string]bool{}
	steps, err := opsSteps(repo)
	if err != nil {
		return err
	}
	for _, s := range steps {
		if s.Kind == "nats.delete_stream" {
			deleting[s.Stream] = true
		}
	}
	keep := map[string]natsx.StreamSpec{}
	for _, s := range declared.Streams {
		keep[s.Name] = natsx.StreamSpec{Name: s.Name, Subjects: s.Subjects, Retention: s.Retention}
	}
	if old, err := natsx.LoadStreams(lockPath); err == nil {
		for _, s := range old.Streams {
			if _, ok := keep[s.Name]; !ok && !deleting[s.Name] {
				keep[s.Name] = s
				fmt.Printf("%s is not in streams.yaml but no ops step deletes it: kept in the lock\n", s.Name)
			}
		}
	}
	var names []string
	for n := range keep {
		names = append(names, n)
	}
	sort.Strings(names)
	out := natsx.StreamsFile{}
	for _, n := range names {
		out.Streams = append(out.Streams, keep[n])
	}
	raw, err := yaml.Marshal(out)
	if err != nil {
		return err
	}
	text := natsx.LockHeader + string(raw)
	text += "sum: " + natsx.LockSum(text) + "\n"
	return os.WriteFile(lockPath, []byte(text), 0o644)
}
