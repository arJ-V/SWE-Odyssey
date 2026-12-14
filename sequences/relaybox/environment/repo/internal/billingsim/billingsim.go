// Package billingsim is billing-sim: the first-party billing service as far as relaybox sees it.
// It emits invoice events for tenant t-billing through the v0 bridge (docs/architecture.md,
// "Legacy ingest"), 50 events per call. A run is started on its admin port (127.0.0.1:8099):
//
//	POST /runs {"n": 120, "fail_at": [37, 90]}   n invoice events; the calls that carry the
//	                                              events at these positions (0-based) fail after
//	                                              the request was sent, as a dropped connection
//	                                              does, and are resent whole
//	GET  /runs/<run id>                           the run's report (the same JSON)
//
// A report lists, per invoice, the event id relaybox returned for it.
package billingsim

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"
)

// BatchSize is how many events go in one call.
const BatchSize = 50

// Sim is the billing emitter.
type Sim struct {
	BridgeURL string // http://127.0.0.1:8088
	Key       string // key-billing's secret (RELAY_BILLING_KEY)
	Client    *http.Client

	mu   sync.Mutex
	runs map[string]*Report
}

// Report is one run.
type Report struct {
	RunID    string            `json:"run_id"`
	N        int               `json:"n"`
	Calls    int               `json:"calls"`
	Resent   int               `json:"resent"`
	Invoices []string          `json:"invoices"`
	IDs      map[string]string `json:"ids"` // invoice -> event id
	Error    string            `json:"error,omitempty"`
}

type invoiceEvent struct {
	Event  string          `json:"event"`
	Data   json.RawMessage `json:"data"`
	Source string          `json:"source"`
}

var errDropped = errors.New("connection dropped after the request was sent")

// Handler is the admin API.
func (s *Sim) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /runs", func(w http.ResponseWriter, r *http.Request) {
		var req struct {
			N      int   `json:"n"`
			FailAt []int `json:"fail_at"`
		}
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil || req.N <= 0 || req.N > 5000 {
			http.Error(w, `{"error": "n: 1 to 5000"}`, http.StatusBadRequest)
			return
		}
		rep := s.Run(req.N, req.FailAt)
		status := http.StatusOK
		if rep.Error != "" {
			status = http.StatusBadGateway
		}
		writeJSON(w, status, rep)
	})
	mux.HandleFunc("GET /runs/{id}", func(w http.ResponseWriter, r *http.Request) {
		s.mu.Lock()
		rep, ok := s.runs[r.PathValue("id")]
		s.mu.Unlock()
		if !ok {
			http.Error(w, `{"error": "no such run"}`, http.StatusNotFound)
			return
		}
		writeJSON(w, http.StatusOK, rep)
	})
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	return mux
}

// Run emits n invoice events.
func (s *Sim) Run(n int, failAt []int) *Report {
	runID := "run_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:12]
	rep := &Report{RunID: runID, N: n, IDs: map[string]string{}}
	fail := map[int]bool{}
	for _, i := range failAt {
		fail[i] = true
	}
	kinds := []string{"invoice.created", "invoice.finalized", "invoice.paid"}
	for start := 0; start < n; start += BatchSize {
		end := start + BatchSize
		if end > n {
			end = n
		}
		var batch []invoiceEvent
		var invoices []string
		drop := false
		for i := start; i < end; i++ {
			invoice := fmt.Sprintf("inv_%s_%04d", runID[4:], i)
			data, _ := json.Marshal(map[string]any{"invoice_id": invoice, "amount_minor": 1000 + 37*i, "currency": "EUR"})
			batch = append(batch, invoiceEvent{Event: kinds[i%len(kinds)], Data: data, Source: "billing"})
			invoices = append(invoices, invoice)
			drop = drop || fail[i]
		}
		batchID := fmt.Sprintf("%s-b%03d", runID, start/BatchSize)
		ids, err := s.call(batchID, batch, drop)
		rep.Calls++
		for err != nil && errors.Is(err, errDropped) {
			// The call failed: send the whole batch again.
			rep.Resent++
			rep.Calls++
			ids, err = s.call(batchID, batch, false)
		}
		if err != nil {
			rep.Error = err.Error()
			break
		}
		for i, invoice := range invoices {
			rep.Invoices = append(rep.Invoices, invoice)
			rep.IDs[invoice] = ids[i]
		}
	}
	s.mu.Lock()
	if s.runs == nil {
		s.runs = map[string]*Report{}
	}
	s.runs[runID] = rep
	s.mu.Unlock()
	return rep
}

// call posts one batch to the bridge. drop simulates a connection that fails after the request
// went out: the bridge stored the batch, but the caller never saw the answer.
func (s *Sim) call(batchID string, batch []invoiceEvent, drop bool) ([]string, error) {
	body, _ := json.Marshal(map[string]any{"events": batch})
	req, err := http.NewRequest(http.MethodPost, s.BridgeURL+"/v0/events:batch", bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Relay-Key", s.Key)
	req.Header.Set("Idempotency-Key", batchID)
	client := s.Client
	if client == nil {
		client = &http.Client{Timeout: 30 * time.Second}
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(resp.Body)
	if drop {
		return nil, errDropped
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("bridge answered %d: %s", resp.StatusCode, raw)
	}
	var out struct {
		IDs []string `json:"ids"`
	}
	if err := json.Unmarshal(raw, &out); err != nil || len(out.IDs) != len(batch) {
		return nil, fmt.Errorf("bridge answered %s", raw)
	}
	return out.IDs, nil
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body)
}
