package delivery

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/sdk/go/relaysig"
)

func TestSenderSignsWhatTheSDKVerifies(t *testing.T) {
	clock.Use(time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC))
	var got *http.Request
	var body []byte
	rx := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		got = r
		body, _ = io.ReadAll(r.Body)
		w.WriteHeader(http.StatusNoContent)
	}))
	defer rx.Close()
	s := NewSender()
	res := s.Send(context.Background(), Request{DeliveryID: "dlv_1", EventID: "evt_1", EventType: "order.paid", Attempt: 2,
		URL: rx.URL, Secret: "whsec_test", Body: []byte(`{"order":"o-1"}`)})
	if res.Err != nil || res.Status != http.StatusNoContent {
		t.Fatalf("result %+v", res)
	}
	for name, want := range map[string]string{"Content-Type": "application/json", "User-Agent": UserAgent,
		"X-Relay-Delivery": "dlv_1", "X-Relay-Event": "evt_1", "X-Relay-Event-Type": "order.paid", "X-Relay-Attempt": "2"} {
		if v := got.Header.Get(name); v != want {
			t.Errorf("%s = %q, want %q", name, v, want)
		}
	}
	if got.Header.Get("X-Relay-Replay") != "" {
		t.Error("a first send is not marked as a replay")
	}
	if err := relaysig.Verify(got.Header, body, []string{"whsec_test"}, clock.Now()); err != nil {
		t.Fatalf("the SDK does not verify what the Sender signed: %v", err)
	}
	if err := relaysig.Verify(got.Header, body, []string{"whsec_other"}, clock.Now()); err == nil {
		t.Fatal("verified under another secret")
	}
}

func TestSenderMarksReplays(t *testing.T) {
	clock.Use(time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC))
	var replay string
	rx := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		replay = r.Header.Get("X-Relay-Replay")
	}))
	defer rx.Close()
	NewSender().Send(context.Background(), Request{DeliveryID: "d", URL: rx.URL, Secret: "s", Replay: true})
	if replay != "true" {
		t.Fatalf("X-Relay-Replay %q", replay)
	}
}

func TestSenderTimesOut(t *testing.T) {
	clock.Use(time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC))
	t.Setenv("RELAY_HTTP_TIMEOUT", "50ms")
	release := make(chan struct{})
	rx := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { <-release }))
	defer rx.Close()
	defer close(release)
	res := NewSender().Send(context.Background(), Request{DeliveryID: "d", URL: rx.URL, Secret: "s"})
	if out := Classify(res); out.Class != Timeout {
		t.Fatalf("a receiver past the timeout: %s (%v)", out.Class, res.Err)
	}
}

func TestSenderTransportError(t *testing.T) {
	clock.Use(time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC))
	rx := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) {}))
	url := rx.URL
	rx.Close()
	if out := Classify(NewSender().Send(context.Background(), Request{DeliveryID: "d", URL: url, Secret: "s"})); out.Class != TransportError {
		t.Fatalf("a closed port: %s", out.Class)
	}
}
