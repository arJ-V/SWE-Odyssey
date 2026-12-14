// Package natsx connects relaybox to NATS and holds the names and shapes of its streams.
//
// A process connects as its identity: NATS_URL with NATS_USER and NATS_PASSWORD from the
// environment (graders and `relayctl up` pass them), or, in a developer's shell, from the identity
// file RELAY_IDENTITY_FILE points to (credentials.env: KEY=VALUE lines).
package natsx

import (
	"bufio"
	"fmt"
	"os"
	"strings"
	"time"

	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"
)

// Connect connects to the system's account (RELAY).
func Connect(name string) (*nats.Conn, error) {
	return connect(name, IdentityValue("NATS_USER"), IdentityValue("NATS_PASSWORD"))
}

// ConnectRehearse connects to the scratch account of `relayctl deploy --rehearse` (REHEARSE).
func ConnectRehearse(name string) (*nats.Conn, error) {
	user := IdentityValue("NATS_REHEARSE_USER")
	if user == "" {
		return nil, fmt.Errorf("no NATS_REHEARSE_USER in the environment or %s", os.Getenv("RELAY_IDENTITY_FILE"))
	}
	return connect(name, user, IdentityValue("NATS_REHEARSE_PASSWORD"))
}

func connect(name, user, password string) (*nats.Conn, error) {
	url := IdentityValue("NATS_URL")
	if url == "" {
		url = nats.DefaultURL
	}
	opts := []nats.Option{nats.Name(name), nats.MaxReconnects(-1), nats.ReconnectWait(250 * time.Millisecond)}
	if user != "" {
		opts = append(opts, nats.UserInfo(user, password))
	}
	nc, err := nats.Connect(url, opts...)
	if err != nil {
		return nil, fmt.Errorf("connect to NATS at %s as %q: %w", url, user, err)
	}
	return nc, nil
}

// JetStream is the JetStream API of a connection.
func JetStream(nc *nats.Conn) (jetstream.JetStream, error) {
	return jetstream.New(nc)
}

// IdentityValue is an identity setting: the environment first, then the identity file.
func IdentityValue(key string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	path := os.Getenv("RELAY_IDENTITY_FILE")
	if path == "" {
		return ""
	}
	f, err := os.Open(path)
	if err != nil {
		return ""
	}
	defer f.Close()
	scan := bufio.NewScanner(f)
	for scan.Scan() {
		k, v, ok := strings.Cut(strings.TrimSpace(scan.Text()), "=")
		if ok && k == key {
			return v
		}
	}
	return ""
}
