package chunked

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"strings"
	"testing"

	"odyssey/blobstore/internal/checksum"
	"odyssey/blobstore/internal/sigv4"
)

// AWS's chunked-upload example: 66,560 bytes of 'a' in chunks of 65,536 and 1,024, with the
// published chunk signatures.
func awsExample() (*Verifier, []byte) {
	key := sigv4.SigningKey("wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "20130524", "us-east-1", "s3")
	v := &Verifier{Key: key, AmzDate: "20130524T000000Z", Scope: "20130524/us-east-1/s3/aws4_request",
		Seed: "4f232c4386841ef735655705268965c44a0e4690baa4adea153f7db9fa80a0a9"}
	var b bytes.Buffer
	fmt.Fprintf(&b, "10000;chunk-signature=ad80c730a21e5b8d04586a2213dd63b9a0e99e0e2307b0ade35a65485a288648\r\n%s\r\n", strings.Repeat("a", 65536))
	fmt.Fprintf(&b, "400;chunk-signature=0055627c9e194cb4542bae2aa5492e3c1575bbb81b612b7d234b86a503ef5497\r\n%s\r\n", strings.Repeat("a", 1024))
	b.WriteString("0;chunk-signature=b6c6ea8a5354eaf15b3cb7646744f4275b71ea724fed81ceb9323e279d449df9\r\n\r\n")
	return v, b.Bytes()
}

func TestAWSChunkedExample(t *testing.T) {
	v, body := awsExample()
	if len(body) != 66824 {
		t.Fatalf("encoded length %d, the example's Content-Length is 66824", len(body))
	}
	got, err := io.ReadAll(New(bytes.NewReader(body), v, false))
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 66560 || strings.Trim(string(got), "a") != "" {
		t.Fatalf("decoded %d bytes", len(got))
	}
}

func TestTamperedChunkIsRefused(t *testing.T) {
	v, body := awsExample()
	body[100] = 'b' // inside the first chunk's data
	_, err := io.ReadAll(New(bytes.NewReader(body), v, false))
	if !errors.Is(err, ErrSignature) {
		t.Fatalf("err = %v, want ErrSignature", err)
	}
	v, body = awsExample()
	body = bytes.Replace(body, []byte("0055627c"), []byte("0055627d"), 1)
	if _, err := io.ReadAll(New(bytes.NewReader(body), v, false)); !errors.Is(err, ErrSignature) {
		t.Fatalf("err = %v, want ErrSignature", err)
	}
	v, body = awsExample()
	if _, err := io.ReadAll(New(bytes.NewReader(body[:len(body)-90]), v, false)); err == nil {
		t.Fatal("a truncated body was accepted")
	}
}

// sign builds a signed chunked body with a trailer, as a client would.
func sign(v *Verifier, chunks []string, trailer string) []byte {
	var b bytes.Buffer
	prev := v.Seed
	for _, c := range append(chunks, "") {
		sig := sigv4.Sign(v.Key, sigv4.ChunkStringToSign(v.AmzDate, v.Scope, prev, sigv4.HexSHA256(c)))
		fmt.Fprintf(&b, "%x;chunk-signature=%s\r\n", len(c), sig)
		if c != "" {
			b.WriteString(c + "\r\n")
		}
		prev = sig
	}
	if trailer != "" {
		ts := sigv4.Sign(v.Key, sigv4.TrailerStringToSign(v.AmzDate, v.Scope, prev, sigv4.HexSHA256(trailer+"\n")))
		fmt.Fprintf(&b, "%s\r\nx-amz-trailer-signature:%s\r\n\r\n", trailer, ts)
	} else {
		b.WriteString("\r\n")
	}
	return b.Bytes()
}

func TestSignedTrailer(t *testing.T) {
	v, _ := awsExample()
	crc := checksum.Sum("CRC32C", []byte("hello world"))
	body := sign(v, []string{"hello ", "world"}, "x-amz-checksum-crc32c:"+crc)
	r := New(bytes.NewReader(body), v, true)
	got, err := io.ReadAll(r)
	if err != nil || string(got) != "hello world" || r.Trailers["x-amz-checksum-crc32c"] != crc {
		t.Fatalf("%q %v %v", got, err, r.Trailers)
	}
	bad := bytes.Replace(body, []byte(crc), []byte(checksum.Sum("CRC32C", []byte("x"))), 1)
	if _, err := io.ReadAll(New(bytes.NewReader(bad), v, true)); !errors.Is(err, ErrSignature) {
		t.Fatalf("a changed trailer: err = %v", err)
	}
}

func TestUnsignedTrailer(t *testing.T) {
	body := "5\r\nhello\r\n6\r\n world\r\n0\r\nx-amz-checksum-crc32:DUoRhQ==\r\n\r\n"
	r := New(strings.NewReader(body), nil, true)
	got, err := io.ReadAll(r)
	if err != nil || string(got) != "hello world" || r.Trailers["x-amz-checksum-crc32"] != "DUoRhQ==" {
		t.Fatalf("%q %v %v", got, err, r.Trailers)
	}
	if _, err := io.ReadAll(New(strings.NewReader("zz\r\nhello"), nil, true)); !errors.Is(err, ErrFormat) {
		t.Fatalf("err = %v", err)
	}
}
