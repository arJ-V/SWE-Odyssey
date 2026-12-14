// Package delivery sends webhook requests and classifies what came back.
//
// Sender is the only code that makes an HTTP request to a receiver (ADR 0003; `relayctl verify`,
// H3-send-path): first sends, retries, probes, releases and Admin.ReplayDelivery alike, so every
// request carries the same headers and is signed the same way (docs/signing.md).
package delivery

import (
	"bytes"
	"context"
	"io"
	"net/http"
	"os"
	"strconv"
	"time"

	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/signing"
)

// UserAgent is sent with every request.
const UserAgent = "relaybox-webhooks/1.0"

// Sender posts signed webhook requests.
type Sender struct {
	Client *http.Client
}

// NewSender makes a Sender whose requests time out after RELAY_HTTP_TIMEOUT (deploy/env/relay.env;
// 2 s by default).
func NewSender() *Sender {
	timeout := 2 * time.Second
	if v, err := time.ParseDuration(os.Getenv("RELAY_HTTP_TIMEOUT")); err == nil && v > 0 {
		timeout = v
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.MaxIdleConnsPerHost = 32
	return &Sender{Client: &http.Client{Timeout: timeout, Transport: transport}}
}

// Request is one webhook request to make.
type Request struct {
	DeliveryID string
	EventID    string
	EventType  string
	Attempt    int
	URL        string
	Secret     string // the endpoint's signing secret
	Body       []byte
	Replay     bool
}

// Result is what happened to a request.
type Result struct {
	Status   int
	Header   http.Header
	Err      error
	Duration time.Duration
}

// Send signs and posts the request.
func (s *Sender) Send(ctx context.Context, r Request) Result {
	t := clock.Now().Unix()
	signature := signing.Sign(r.Secret, signing.Canonical(r.DeliveryID, t, r.Body))
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, r.URL, bytes.NewReader(r.Body))
	if err != nil {
		return Result{Err: err}
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("User-Agent", UserAgent)
	req.Header.Set(signing.HeaderDelivery, r.DeliveryID)
	req.Header.Set("X-Relay-Event", r.EventID)
	req.Header.Set("X-Relay-Event-Type", r.EventType)
	req.Header.Set("X-Relay-Attempt", strconv.Itoa(r.Attempt))
	if r.Replay {
		req.Header.Set("X-Relay-Replay", "true")
	}
	req.Header.Set(signing.HeaderSignature, signing.SignatureHeader(t, signature))
	started := clock.Real()
	resp, err := s.Client.Do(req)
	elapsed := clock.Since(started)
	if err != nil {
		return Result{Err: err, Duration: elapsed}
	}
	defer resp.Body.Close()
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 64<<10))
	return Result{Status: resp.StatusCode, Header: resp.Header, Duration: elapsed}
}
