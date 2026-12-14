// Package api carries the API's registries into the binaries that enforce them: the rpc
// registry (auth and idempotency interceptors) and the outbox kinds (the change relay). The
// protos themselves are compiled into gen/ by `relayctl gen`.
package api

import _ "embed"

// RPCRegistry is rpc_registry.yaml as built.
//
//go:embed rpc_registry.yaml
var RPCRegistry []byte

// Kinds is events/kinds.yaml as built.
//
//go:embed events/kinds.yaml
var Kinds []byte
