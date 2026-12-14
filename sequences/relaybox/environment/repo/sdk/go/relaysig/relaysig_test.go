package relaysig

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"strconv"
	"testing"
	"time"
)

type vector struct {
	Name       string `json:"name"`
	Secret     string `json:"secret"`
	DeliveryID string `json:"delivery_id"`
	T          int64  `json:"t"`
	Headers    []struct {
		Name  string `json:"name"`
		Value string `json:"value"`
	} `json:"headers"`
	Body      string `json:"body"`
	Canonical string `json:"canonical"`
	Signature string `json:"signature"`
}

func loadVectors(t *testing.T) []vector {
	raw, err := os.ReadFile("testdata/vectors.json")
	if err != nil {
		t.Fatal(err)
	}
	var file struct {
		Vectors []vector `json:"vectors"`
	}
	if err := json.Unmarshal(raw, &file); err != nil {
		t.Fatal(err)
	}
	return file.Vectors
}

func request(v vector, signatures ...string) http.Header {
	h := http.Header{}
	h.Set("X-Relay-Delivery", v.DeliveryID)
	value := "t=" + strconv.FormatInt(v.T, 10)
	for _, s := range signatures {
		value += ",v1=" + s
	}
	h.Set("X-Relay-Signature", value)
	var names []string
	for _, hd := range v.Headers {
		h.Add(hd.Name, hd.Value)
		names = append(names, hd.Name)
	}
	if len(names) > 0 {
		h.Set("X-Relay-Signed-Headers", joinLower(names))
	}
	return h
}

func joinLower(names []string) string {
	out := ""
	for i, n := range names {
		if i > 0 {
			out += ","
		}
		for _, c := range n {
			if c >= 'A' && c <= 'Z' {
				c += 'a' - 'A'
			}
			out += string(c)
		}
	}
	return out
}

func TestVectorsVerify(t *testing.T) {
	for _, v := range loadVectors(t) {
		h := request(v, v.Signature)
		lines, err := SignedHeaderLines(h)
		if err != nil {
			t.Fatalf("%s: %v", v.Name, err)
		}
		if got := Canonical(v.DeliveryID, v.T, lines, []byte(v.Body)); got != v.Canonical {
			t.Errorf("%s: canonical %q, want %q", v.Name, got, v.Canonical)
		}
		if err := Verify(h, []byte(v.Body), []string{v.Secret}, time.Unix(v.T+10, 0)); err != nil {
			t.Errorf("%s: %v", v.Name, err)
		}
		if err := Verify(h, []byte(v.Body+" "), []string{v.Secret}, time.Unix(v.T, 0)); !errors.Is(err, ErrMismatch) {
			t.Errorf("%s: a changed body verified (%v)", v.Name, err)
		}
		if err := Verify(h, []byte(v.Body), []string{v.Secret}, time.Unix(v.T+301, 0)); !errors.Is(err, ErrExpired) {
			t.Errorf("%s: an old signature verified (%v)", v.Name, err)
		}
	}
}

func sign(secret, canonical string) string {
	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write([]byte(canonical))
	return hex.EncodeToString(mac.Sum(nil))
}

func TestAnyOfSeveralSignaturesAndSecrets(t *testing.T) {
	v := loadVectors(t)[1]
	other := sign("whsec_the-next-secret", v.Canonical)
	h := request(v, other, v.Signature)
	for _, secrets := range [][]string{{v.Secret}, {"whsec_the-next-secret"}, {"whsec_unrelated", v.Secret}} {
		if err := Verify(h, []byte(v.Body), secrets, time.Unix(v.T, 0)); err != nil {
			t.Errorf("secrets %v: %v", secrets, err)
		}
	}
	if err := Verify(h, []byte(v.Body), []string{"whsec_unrelated"}, time.Unix(v.T, 0)); !errors.Is(err, ErrMismatch) {
		t.Errorf("an unrelated secret verified (%v)", err)
	}
}

func TestSignedHeadersAreCovered(t *testing.T) {
	v := vector{Name: "headers", Secret: "whsec_headers", DeliveryID: "dlv_h", T: 1772442000, Body: `{"ok":true}`}
	v.Headers = append(v.Headers, struct {
		Name  string `json:"name"`
		Value string `json:"value"`
	}{"X-Team", " Billing Ops "})
	h := request(v)
	lines, _ := SignedHeaderLines(h)
	if len(lines) != 1 || lines[0] != "x-team:Billing Ops" {
		t.Fatalf("lines %q", lines)
	}
	h = request(v, sign(v.Secret, Canonical(v.DeliveryID, v.T, lines, []byte(v.Body))))
	if err := Verify(h, []byte(v.Body), []string{v.Secret}, time.Unix(v.T, 0)); err != nil {
		t.Fatal(err)
	}
	h.Set("X-Team", "Platform")
	if err := Verify(h, []byte(v.Body), []string{v.Secret}, time.Unix(v.T, 0)); !errors.Is(err, ErrMismatch) {
		t.Errorf("a changed signed header verified (%v)", err)
	}
	h.Del("X-Team")
	if err := Verify(h, []byte(v.Body), []string{v.Secret}, time.Unix(v.T, 0)); !errors.Is(err, ErrMalformed) {
		t.Errorf("a missing signed header verified (%v)", err)
	}
}

func TestReserved(t *testing.T) {
	for _, name := range []string{"Host", "content-type", "X-Relay-Attempt", "user-agent"} {
		if !Reserved(name) {
			t.Errorf("%s is reserved", name)
		}
	}
	if Reserved("X-Acme-Env") {
		t.Error("X-Acme-Env is not reserved")
	}
}
