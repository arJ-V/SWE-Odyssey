// Command relaysig-verify checks one recorded webhook request with the customer SDK.
//
//	relaysig-verify < request.json
//
// request.json: {"headers": {"X-Relay-Signature": "...", ...}, "body": "..." | "body_b64": "...",
// "secrets": ["whsec_..."], "now": <unix seconds>}. It prints "ok" and exits 0 when the request
// verifies, or prints why not and exits 1.
package main

import (
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"time"

	"relaybox.invalid/relay/sdk/go/relaysig"
)

func main() {
	var in struct {
		Headers map[string]string `json:"headers"`
		Body    string            `json:"body"`
		BodyB64 string            `json:"body_b64"`
		Secrets []string          `json:"secrets"`
		Now     int64             `json:"now"`
	}
	if err := json.NewDecoder(os.Stdin).Decode(&in); err != nil {
		fmt.Println("bad input:", err)
		os.Exit(2)
	}
	body := []byte(in.Body)
	if in.BodyB64 != "" {
		b, err := base64.StdEncoding.DecodeString(in.BodyB64)
		if err != nil {
			fmt.Println("bad body_b64:", err)
			os.Exit(2)
		}
		body = b
	}
	h := http.Header{}
	for k, v := range in.Headers {
		h.Set(k, v)
	}
	if err := relaysig.Verify(h, body, in.Secrets, time.Unix(in.Now, 0)); err != nil {
		fmt.Println(err)
		os.Exit(1)
	}
	fmt.Println("ok")
}
