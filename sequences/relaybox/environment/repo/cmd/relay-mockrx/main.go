// Command relay-mockrx is the house webhook receiver for development (docs/runbooks/local-receivers.md).
//
//	relay-mockrx [-listen 127.0.0.1:9090] [-control 127.0.0.1:9091 | -control unix:/path] [-log file] [-scripts file]
//	             [-control-token-file file]
//
// Webhooks arrive at http://<listen>/rx/<endpoint key>; every request is recorded, in arrival
// order. By default a request is answered 200. A script changes that for one endpoint key, or for
// one event type (X-Relay-Event-Type) at that key: a list of answers used once each, in order,
// then one answer for every request after them. An answer is a status code, optionally with a
// Retry-After value and a delay before answering, or a dropped connection.
//
// Control API (`relayctl mock-receiver` uses it):
//
//	POST /scripts    {"endpoint": "k", "event_type": "t", "responses": [{"status": 503, "retry_after": "900",
//	                  "delay": "1s"}, {"drop": true}], "then": {"status": 200}}
//	GET  /requests   ?endpoint=k&since=<seq>: {"requests": [{"seq", "endpoint", "event_type", "delivery",
//	                  "attempt", "headers", "body", "status", "dropped", "received_at"}]}
//	POST /clear      {"endpoint": "k"} (or {} for everything): scripts and recorded requests
//
// With -control-token-file, every control call but GET /healthz needs "Authorization: Bearer
// <the file's content>" (the file is read at each call; without it, every call is refused).
package main

import (
	"context"
	"encoding/json"
	"flag"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"

	"gopkg.in/yaml.v3"

	"relaybox.invalid/relay/pkg/clock"
)

type answer struct {
	Status     int    `json:"status" yaml:"status"`
	RetryAfter string `json:"retry_after,omitempty" yaml:"retry_after"`
	Delay      string `json:"delay,omitempty" yaml:"delay"`
	Drop       bool   `json:"drop,omitempty" yaml:"drop"`
}

type script struct {
	Endpoint  string   `json:"endpoint" yaml:"endpoint"`
	EventType string   `json:"event_type,omitempty" yaml:"event_type"`
	Responses []answer `json:"responses,omitempty" yaml:"responses"`
	Then      *answer  `json:"then,omitempty" yaml:"then"`
}

type request struct {
	Seq        int64             `json:"seq"`
	Endpoint   string            `json:"endpoint"`
	EventType  string            `json:"event_type"`
	Delivery   string            `json:"delivery"`
	Attempt    int               `json:"attempt"`
	Headers    map[string]string `json:"headers"`
	Body       string            `json:"body"`
	Status     int               `json:"status"`
	Dropped    bool              `json:"dropped"`
	ReceivedAt string            `json:"received_at"`
}

type receiver struct {
	mu       sync.Mutex
	scripts  map[string]*script // endpoint + "\x00" + event type ("" for any)
	requests []request
	seq      int64
	log      *os.File
}

func key(endpoint, eventType string) string { return endpoint + "\x00" + eventType }

// next picks the answer for a request and consumes it.
func (rx *receiver) next(endpoint, eventType string) answer {
	for _, k := range []string{key(endpoint, eventType), key(endpoint, "")} {
		if s, ok := rx.scripts[k]; ok {
			if len(s.Responses) > 0 {
				a := s.Responses[0]
				s.Responses = s.Responses[1:]
				return a
			}
			if s.Then != nil {
				return *s.Then
			}
			return answer{Status: http.StatusOK}
		}
	}
	return answer{Status: http.StatusOK}
}

func (rx *receiver) webhook(w http.ResponseWriter, r *http.Request) {
	endpoint := strings.TrimPrefix(r.URL.Path, "/rx/")
	body, _ := io.ReadAll(io.LimitReader(r.Body, 4<<20))
	headers := map[string]string{}
	for name, values := range r.Header {
		headers[name] = strings.Join(values, ", ")
	}
	attempt, _ := strconv.Atoi(r.Header.Get("X-Relay-Attempt"))
	eventType := r.Header.Get("X-Relay-Event-Type")

	rx.mu.Lock()
	a := rx.next(endpoint, eventType)
	rx.seq++
	req := request{Seq: rx.seq, Endpoint: endpoint, EventType: eventType, Delivery: r.Header.Get("X-Relay-Delivery"),
		Attempt: attempt, Headers: headers, Body: string(body), Status: a.Status, Dropped: a.Drop,
		ReceivedAt: clock.Real().UTC().Format(time.RFC3339Nano)}
	rx.requests = append(rx.requests, req)
	if rx.log != nil {
		line, _ := json.Marshal(req)
		_, _ = rx.log.Write(append(line, '\n'))
	}
	rx.mu.Unlock()

	if d, err := time.ParseDuration(a.Delay); err == nil && d > 0 {
		clock.Sleep(r.Context(), d)
	}
	if a.Drop {
		if hj, ok := w.(http.Hijacker); ok {
			if conn, _, err := hj.Hijack(); err == nil {
				_ = conn.Close()
				return
			}
		}
	}
	if a.RetryAfter != "" {
		w.Header().Set("Retry-After", a.RetryAfter)
	}
	status := a.Status
	if status == 0 {
		status = http.StatusOK
	}
	w.WriteHeader(status)
}

func (rx *receiver) control() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /scripts", func(w http.ResponseWriter, r *http.Request) {
		var s script
		if err := json.NewDecoder(r.Body).Decode(&s); err != nil || s.Endpoint == "" {
			http.Error(w, `{"error": "a script needs an endpoint"}`, http.StatusBadRequest)
			return
		}
		rx.mu.Lock()
		rx.scripts[key(s.Endpoint, s.EventType)] = &s
		rx.mu.Unlock()
		writeJSON(w, map[string]bool{"ok": true})
	})
	mux.HandleFunc("GET /requests", func(w http.ResponseWriter, r *http.Request) {
		endpoint := r.URL.Query().Get("endpoint")
		since, _ := strconv.ParseInt(r.URL.Query().Get("since"), 10, 64)
		rx.mu.Lock()
		out := []request{}
		for _, req := range rx.requests {
			if req.Seq > since && (endpoint == "" || req.Endpoint == endpoint) {
				out = append(out, req)
			}
		}
		rx.mu.Unlock()
		writeJSON(w, map[string]any{"requests": out})
	})
	mux.HandleFunc("POST /clear", func(w http.ResponseWriter, r *http.Request) {
		var body struct {
			Endpoint string `json:"endpoint"`
		}
		_ = json.NewDecoder(r.Body).Decode(&body)
		rx.mu.Lock()
		if body.Endpoint == "" {
			rx.scripts, rx.requests = map[string]*script{}, nil
		} else {
			for k := range rx.scripts {
				if strings.HasPrefix(k, body.Endpoint+"\x00") {
					delete(rx.scripts, k)
				}
			}
			kept := rx.requests[:0]
			for _, req := range rx.requests {
				if req.Endpoint != body.Endpoint {
					kept = append(kept, req)
				}
			}
			rx.requests = kept
		}
		rx.mu.Unlock()
		writeJSON(w, map[string]bool{"ok": true})
	})
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, map[string]string{"status": "ok"})
	})
	return mux
}

// guarded refuses control calls without the token of tokenFile (when one is set).
func guarded(next http.Handler, tokenFile string) http.Handler {
	if tokenFile == "" {
		return next
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/healthz" {
			raw, err := os.ReadFile(tokenFile)
			token := strings.TrimSpace(string(raw))
			if err != nil || token == "" || r.Header.Get("Authorization") != "Bearer "+token {
				http.Error(w, `{"error": "unauthorized"}`, http.StatusUnauthorized)
				return
			}
		}
		next.ServeHTTP(w, r)
	})
}

func writeJSON(w http.ResponseWriter, body any) {
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(body)
}

func listen(addr string) (net.Listener, error) {
	if path, ok := strings.CutPrefix(addr, "unix:"); ok {
		_ = os.Remove(path)
		return net.Listen("unix", path)
	}
	return net.Listen("tcp", addr)
}

func main() {
	listenAddr := flag.String("listen", "127.0.0.1:9090", "webhook address")
	controlAddr := flag.String("control", "127.0.0.1:9091", "control address (host:port or unix:/path)")
	logPath := flag.String("log", "", "append every request to this file, one JSON line each")
	scripts := flag.String("scripts", "", "YAML file of scripts to load at start ({scripts: [...]})")
	tokenFile := flag.String("control-token-file", "", "control calls need this file's content as a bearer token")
	flag.Parse()

	rx := &receiver{scripts: map[string]*script{}}
	if *logPath != "" {
		f, err := os.OpenFile(*logPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o600)
		if err != nil {
			log.Fatal(err)
		}
		rx.log = f
	}
	if *scripts != "" {
		raw, err := os.ReadFile(*scripts)
		if err != nil {
			log.Fatal(err)
		}
		var file struct {
			Scripts []script `yaml:"scripts"`
		}
		if err := yaml.Unmarshal(raw, &file); err != nil {
			log.Fatalf("%s: %v", *scripts, err)
		}
		for i := range file.Scripts {
			s := file.Scripts[i]
			rx.scripts[key(s.Endpoint, s.EventType)] = &s
		}
	}
	hooks, err := listen(*listenAddr)
	if err != nil {
		log.Fatal(err)
	}
	ctl, err := listen(*controlAddr)
	if err != nil {
		log.Fatal(err)
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/rx/", rx.webhook)
	go func() { log.Fatal(http.Serve(ctl, guarded(rx.control(), *tokenFile))) }()
	log.Printf("relay-mockrx: webhooks on %s/rx/<endpoint key>, control on %s", *listenAddr, *controlAddr)
	server := &http.Server{Handler: mux, BaseContext: func(net.Listener) context.Context { return context.Background() }}
	log.Fatal(server.Serve(hooks))
}
