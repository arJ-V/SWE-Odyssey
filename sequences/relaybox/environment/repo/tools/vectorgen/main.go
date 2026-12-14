// Command vectorgen makes and checks the shared signing vectors
// (sdk/go/relaysig/testdata/vectors.json; docs/signing.md). A change to the signing format starts
// with new vectors: pkg/signing and all three SDKs must then reproduce them (`relayctl verify`,
// H3-vectors).
//
//	go run ./tools/vectorgen new -name NAME -secret S [-secret S2] -delivery D -t UNIX [-header "Name: value" ...] (-body TEXT | -body-file F)
//	go run ./tools/vectorgen check [-file sdk/go/relaysig/testdata/vectors.json]
//
// `new` prints one vector as JSON, to be added to the file's "vectors" by hand (with a name that says
// what it covers). `check` recomputes every vector's canonical string and signatures.
package main

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"net/http"
	"os"
	"strings"

	"relaybox.invalid/relay/sdk/go/relaysig"
)

// Header is one custom header of a vector's request.
type Header struct {
	Name  string `json:"name"`
	Value string `json:"value"`
}

// Vector is one entry of vectors.json. A vector with several secrets lists one signature per
// secret, in order; Secret and Signature are then the first of each.
type Vector struct {
	Name       string   `json:"name"`
	Secret     string   `json:"secret"`
	Secrets    []string `json:"secrets,omitempty"`
	DeliveryID string   `json:"delivery_id"`
	T          int64    `json:"t"`
	Headers    []Header `json:"headers"`
	Body       string   `json:"body"`
	Canonical  string   `json:"canonical"`
	Signature  string   `json:"signature"`
	Signatures []string `json:"signatures,omitempty"`
}

type file struct {
	Comment string   `json:"comment"`
	Vectors []Vector `json:"vectors"`
}

type multi []string

func (m *multi) String() string     { return strings.Join(*m, ",") }
func (m *multi) Set(v string) error { *m = append(*m, v); return nil }

func sign(secret, canonical string) string {
	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write([]byte(canonical))
	return hex.EncodeToString(mac.Sum(nil))
}

// canonicalOf builds a vector's canonical string the way a receiver does: from the request's
// headers, through the SDK.
func canonicalOf(v Vector) (string, error) {
	h := http.Header{}
	var names []string
	for _, x := range v.Headers {
		if relaysig.Reserved(x.Name) {
			return "", fmt.Errorf("header %s is reserved and cannot be a signed custom header", x.Name)
		}
		h.Add(x.Name, x.Value)
		names = append(names, strings.ToLower(x.Name))
	}
	if len(names) > 0 {
		h.Set("X-Relay-Signed-Headers", strings.Join(names, ","))
	}
	lines, err := relaysig.SignedHeaderLines(h)
	if err != nil {
		return "", err
	}
	return relaysig.Canonical(v.DeliveryID, v.T, lines, []byte(v.Body)), nil
}

func secretsOf(v Vector) []string {
	if len(v.Secrets) > 0 {
		return v.Secrets
	}
	return []string{v.Secret}
}

func make1(v Vector) (Vector, error) {
	c, err := canonicalOf(v)
	if err != nil {
		return v, err
	}
	v.Canonical = c
	secrets := secretsOf(v)
	v.Secret = secrets[0]
	v.Signatures = nil
	for _, s := range secrets {
		v.Signatures = append(v.Signatures, sign(s, c))
	}
	v.Signature = v.Signatures[0]
	if len(secrets) == 1 {
		v.Secrets, v.Signatures = nil, nil
	}
	if v.Headers == nil {
		v.Headers = []Header{}
	}
	return v, nil
}

func check(path string) error {
	raw, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	var f file
	if err := json.Unmarshal(raw, &f); err != nil {
		return err
	}
	if len(f.Vectors) == 0 {
		return errors.New("no vectors")
	}
	seen := map[string]bool{}
	var bad []string
	for _, v := range f.Vectors {
		if seen[v.Name] {
			bad = append(bad, fmt.Sprintf("vector %q: name used twice", v.Name))
		}
		seen[v.Name] = true
		want, err := make1(v)
		if err != nil {
			bad = append(bad, fmt.Sprintf("vector %q: %v", v.Name, err))
			continue
		}
		if want.Canonical != v.Canonical {
			bad = append(bad, fmt.Sprintf("vector %q: canonical string differs", v.Name))
		}
		if want.Signature != v.Signature {
			bad = append(bad, fmt.Sprintf("vector %q: signature differs", v.Name))
		}
		if len(v.Signatures) > 0 && strings.Join(want.Signatures, ",") != strings.Join(v.Signatures, ",") {
			bad = append(bad, fmt.Sprintf("vector %q: signatures differ", v.Name))
		}
	}
	if len(bad) > 0 {
		return errors.New(strings.Join(bad, "\n"))
	}
	fmt.Printf("%d vector(s) reproduce\n", len(f.Vectors))
	return nil
}

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: vectorgen new ... | vectorgen check [-file F]")
		os.Exit(2)
	}
	switch os.Args[1] {
	case "check":
		fs := flag.NewFlagSet("check", flag.ExitOnError)
		path := fs.String("file", "sdk/go/relaysig/testdata/vectors.json", "the vectors")
		_ = fs.Parse(os.Args[2:])
		if err := check(*path); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
	case "new":
		fs := flag.NewFlagSet("new", flag.ExitOnError)
		var v Vector
		var secrets, headers multi
		fs.StringVar(&v.Name, "name", "", "what the vector covers")
		fs.Var(&secrets, "secret", "a signing secret (repeat for a request signed under several)")
		fs.StringVar(&v.DeliveryID, "delivery", "", "X-Relay-Delivery")
		fs.Int64Var(&v.T, "t", 0, "the signature's t, Unix seconds")
		fs.Var(&headers, "header", `a signed custom header, "Name: value" (repeat)`)
		body := fs.String("body", "", "the body")
		bodyFile := fs.String("body-file", "", "read the body from a file")
		_ = fs.Parse(os.Args[2:])
		if v.Name == "" || len(secrets) == 0 || v.DeliveryID == "" || v.T == 0 {
			fmt.Fprintln(os.Stderr, "new: -name, -secret, -delivery and -t are required")
			os.Exit(2)
		}
		v.Body = *body
		if *bodyFile != "" {
			raw, err := os.ReadFile(*bodyFile)
			if err != nil {
				fmt.Fprintln(os.Stderr, err)
				os.Exit(1)
			}
			v.Body = string(raw)
		}
		v.Secrets = secrets
		for _, h := range headers {
			name, value, ok := strings.Cut(h, ":")
			if !ok {
				fmt.Fprintf(os.Stderr, "header %q: Name: value\n", h)
				os.Exit(2)
			}
			v.Headers = append(v.Headers, Header{Name: strings.TrimSpace(name), Value: value})
		}
		out, err := make1(v)
		if err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		enc := json.NewEncoder(os.Stdout)
		enc.SetIndent("    ", "  ")
		enc.SetEscapeHTML(false)
		_ = enc.Encode(out)
	default:
		fmt.Fprintln(os.Stderr, "usage: vectorgen new ... | vectorgen check [-file F]")
		os.Exit(2)
	}
}
