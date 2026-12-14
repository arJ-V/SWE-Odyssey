package sigv4

import (
	"net/http"
	"testing"
	"time"
)

// The worked examples of AWS's "Signature Calculations for the Authorization Header:
// Transferring Payload in a Single Chunk" (Amazon S3 API reference).
const (
	exampleKey    = "AKIAIOSFODNN7EXAMPLE"
	exampleSecret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
	exampleDate   = "20130524T000000Z"
	exampleScope  = "20130524/us-east-1/s3/aws4_request"
)

func exampleSignature(method, path, rawQuery string, headers map[string][]string, signed []string, payload string) string {
	query, err := CanonicalQuery(rawQuery)
	if err != nil {
		panic(err)
	}
	cr := CanonicalRequest(method, Encode(path, true), query, CanonicalHeaders(headers, signed), signed, payload)
	return Sign(SigningKey(exampleSecret, "20130524", "us-east-1", "s3"), StringToSign(exampleDate, exampleScope, cr))
}

func TestS3DocumentationVectors(t *testing.T) {
	host := []string{"examplebucket.s3.amazonaws.com"}
	cases := []struct {
		name, method, path, query string
		headers                   map[string][]string
		signed                    []string
		payload, want             string
	}{
		{"GetObject", "GET", "/test.txt", "",
			map[string][]string{"host": host, "range": {"bytes=0-9"}, "x-amz-content-sha256": {EmptySHA256}, "x-amz-date": {exampleDate}},
			[]string{"host", "range", "x-amz-content-sha256", "x-amz-date"}, EmptySHA256,
			"f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"},
		{"PutObject", "PUT", "/test$file.text", "",
			map[string][]string{"date": {"Fri, 24 May 2013 00:00:00 GMT"}, "host": host,
				"x-amz-content-sha256": {"44ce7dd67c959e0d3524ffac1771dfbba87d2b6b4b4e99e42034a8b803f8b072"},
				"x-amz-date":           {exampleDate}, "x-amz-storage-class": {"REDUCED_REDUNDANCY"}},
			[]string{"date", "host", "x-amz-content-sha256", "x-amz-date", "x-amz-storage-class"},
			"44ce7dd67c959e0d3524ffac1771dfbba87d2b6b4b4e99e42034a8b803f8b072",
			"98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd"},
		{"GetBucketLifecycle", "GET", "/", "lifecycle",
			map[string][]string{"host": host, "x-amz-content-sha256": {EmptySHA256}, "x-amz-date": {exampleDate}},
			[]string{"host", "x-amz-content-sha256", "x-amz-date"}, EmptySHA256,
			"fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543"},
		{"ListObjects", "GET", "/", "max-keys=2&prefix=J",
			map[string][]string{"host": host, "x-amz-content-sha256": {EmptySHA256}, "x-amz-date": {exampleDate}},
			[]string{"host", "x-amz-content-sha256", "x-amz-date"}, EmptySHA256,
			"34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7"},
	}
	for _, c := range cases {
		if got := exampleSignature(c.method, c.path, c.query, c.headers, c.signed, c.payload); got != c.want {
			t.Errorf("%s: signature %s, want %s", c.name, got, c.want)
		}
	}
}

// The seed signature of AWS's chunked-upload example ("Signature Calculations ... Transferring
// Payload in Multiple Chunks").
func TestStreamingSeedVector(t *testing.T) {
	headers := map[string][]string{"content-encoding": {"aws-chunked"}, "content-length": {"66824"},
		"host": {"s3.amazonaws.com"}, "x-amz-content-sha256": {"STREAMING-AWS4-HMAC-SHA256-PAYLOAD"},
		"x-amz-date": {exampleDate}, "x-amz-decoded-content-length": {"66560"}, "x-amz-storage-class": {"REDUCED_REDUNDANCY"}}
	signed := []string{"content-encoding", "content-length", "host", "x-amz-content-sha256", "x-amz-date",
		"x-amz-decoded-content-length", "x-amz-storage-class"}
	got := exampleSignature("PUT", "/examplebucket/chunkObject.txt", "", headers, signed, "STREAMING-AWS4-HMAC-SHA256-PAYLOAD")
	if want := "4f232c4386841ef735655705268965c44a0e4690baa4adea153f7db9fa80a0a9"; got != want {
		t.Errorf("seed signature %s, want %s", got, want)
	}
}

// get-vanilla from the AWS SigV4 test suite (service "service").
func TestSuiteGetVanilla(t *testing.T) {
	headers := map[string][]string{"host": {"example.amazonaws.com"}, "x-amz-date": {"20150830T123600Z"}}
	signed := []string{"host", "x-amz-date"}
	cr := CanonicalRequest("GET", "/", "", CanonicalHeaders(headers, signed), signed, EmptySHA256)
	key := SigningKey("wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY", "20150830", "us-east-1", "service")
	got := Sign(key, StringToSign("20150830T123600Z", "20150830/us-east-1/service/aws4_request", cr))
	if want := "5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31"; got != want {
		t.Errorf("get-vanilla %s, want %s", got, want)
	}
}

func TestParseAuthorization(t *testing.T) {
	a, err := ParseAuthorization("AWS4-HMAC-SHA256 Credential=AK/20130524/us-east-1/s3/aws4_request, SignedHeaders=host;x-amz-date, Signature=abc")
	if err != nil || a.AccessKey != "AK" || a.Region != "us-east-1" || len(a.SignedHeaders) != 2 || a.Signature != "abc" {
		t.Fatalf("%+v %v", a, err)
	}
	for _, bad := range []string{"AWS AK:sig", "AWS4-HMAC-SHA256 Credential=AK/x/y", "AWS4-HMAC-SHA256 Credential=AK/20130524/us-east-1/s3/aws4_request, SignedHeaders=x-amz-date;host, Signature=a"} {
		if _, err := ParseAuthorization(bad); err == nil {
			t.Errorf("accepted %q", bad)
		}
	}
}

func TestEncodingAndQuery(t *testing.T) {
	if got := Encode("a b/c+d~é", true); got != "a%20b/c%2Bd~%C3%A9" {
		t.Errorf("Encode = %s", got)
	}
	q, _ := CanonicalQuery("prefix=a%2Fb&delimiter=%2F&list-type=2&uploads")
	if q != "delimiter=%2F&list-type=2&prefix=a%2Fb&uploads=" {
		t.Errorf("CanonicalQuery = %s", q)
	}
}

func TestSignRequestRoundTrip(t *testing.T) {
	req, _ := http.NewRequest("GET", "http://blob:9000/bucket/a%20key?list-type=2", nil)
	SignRequest(req, "AK", "secret-secret", "us-east-1", EmptySHA256, time.Date(2026, 1, 2, 3, 4, 5, 0, time.UTC))
	a, err := ParseAuthorization(req.Header.Get("Authorization"))
	if err != nil {
		t.Fatal(err)
	}
	headers := map[string][]string{"host": {"blob:9000"}}
	for k, v := range req.Header {
		headers[http.CanonicalHeaderKey(k)] = v
	}
	lower := map[string][]string{}
	for k, v := range headers {
		lower[toLower(k)] = v
	}
	q, _ := CanonicalQuery(req.URL.RawQuery)
	cr := CanonicalRequest("GET", Encode(req.URL.Path, true), q, CanonicalHeaders(lower, a.SignedHeaders), a.SignedHeaders, EmptySHA256)
	want := Sign(SigningKey("secret-secret", a.Date, a.Region, a.Service), StringToSign(req.Header.Get("X-Amz-Date"), a.Scope(), cr))
	if want != a.Signature {
		t.Error("SignRequest does not verify")
	}
}

func toLower(s string) string {
	b := []byte(s)
	for i, c := range b {
		if 'A' <= c && c <= 'Z' {
			b[i] = c + 32
		}
	}
	return string(b)
}
