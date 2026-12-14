// Package chunked decodes S3's aws-chunked request bodies:
//
//	STREAMING-AWS4-HMAC-SHA256-PAYLOAD           <hex>;chunk-signature=<sig>\r\n<data>\r\n ... 0;chunk-signature=<sig>\r\n\r\n
//	STREAMING-AWS4-HMAC-SHA256-PAYLOAD-TRAILER   the same, then trailer lines and x-amz-trailer-signature
//	STREAMING-UNSIGNED-PAYLOAD-TRAILER           <hex>\r\n<data>\r\n ... 0\r\n<trailer lines>\r\n
//
// Every chunk signature (and the trailer signature) is verified before the next byte is handed
// out; a reader that returned io.EOF has verified the whole body.
package chunked

import (
	"bufio"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"hash"
	"io"
	"strconv"
	"strings"

	"odyssey/blobstore/internal/sigv4"
)

var (
	// ErrSignature: a chunk or trailer signature is wrong or missing.
	ErrSignature = errors.New("aws-chunked: signature does not match")
	// ErrFormat: the body is not well-formed aws-chunked.
	ErrFormat = errors.New("aws-chunked: malformed body")
)

// Verifier holds what chunk signatures are checked with; nil for an unsigned body.
type Verifier struct {
	Key     []byte // the request's signing key
	AmzDate string
	Scope   string
	Seed    string // the Authorization header's signature
}

const maxLine = 4096

// Reader yields the decoded payload.
type Reader struct {
	br       *bufio.Reader
	v        *Verifier
	trailer  bool
	prev     string
	h        hash.Hash
	sig      string
	left     int64
	inChunk  bool
	done     bool
	err      error
	Trailers map[string]string // lower-case trailer names (x-amz-checksum-*), after io.EOF
	Decoded  int64
}

// New decodes body; trailer says whether trailer lines follow the final chunk.
func New(body io.Reader, v *Verifier, trailer bool) *Reader {
	c := &Reader{br: bufio.NewReaderSize(body, 16<<10), v: v, trailer: trailer, Trailers: map[string]string{}}
	if v != nil {
		c.prev = v.Seed
		c.h = sha256.New()
	}
	return c
}

func (c *Reader) Read(p []byte) (int, error) {
	if c.err != nil {
		return 0, c.err
	}
	for !c.inChunk {
		if c.done {
			return 0, io.EOF
		}
		if err := c.header(); err != nil {
			c.err = err
			return 0, err
		}
	}
	if len(p) == 0 {
		return 0, nil
	}
	if int64(len(p)) > c.left {
		p = p[:c.left]
	}
	n, err := c.br.Read(p)
	if n > 0 {
		if c.h != nil {
			c.h.Write(p[:n])
		}
		c.left -= int64(n)
		c.Decoded += int64(n)
	}
	switch {
	case c.left == 0:
		if e := c.endChunk(); e != nil {
			c.err = e // handed out on the next Read, before any byte of the next chunk
		}
	case err == io.EOF:
		c.err = io.ErrUnexpectedEOF
	case err != nil:
		c.err = err
	}
	return n, nil
}

func (c *Reader) readLine() (string, error) {
	line, err := c.br.ReadSlice('\n')
	if err == bufio.ErrBufferFull || len(line) > maxLine {
		return "", ErrFormat
	}
	if err != nil {
		if err == io.EOF && len(line) == 0 {
			return "", io.EOF
		}
		return "", io.ErrUnexpectedEOF
	}
	s := strings.TrimSuffix(strings.TrimSuffix(string(line), "\n"), "\r")
	return s, nil
}

func (c *Reader) header() error {
	line, err := c.readLine()
	if err == io.EOF {
		return io.ErrUnexpectedEOF
	}
	if err != nil {
		return err
	}
	sizeHex, ext, _ := strings.Cut(line, ";")
	size, perr := strconv.ParseInt(strings.TrimSpace(sizeHex), 16, 64)
	if perr != nil || size < 0 {
		return ErrFormat
	}
	if c.v != nil {
		name, sig, ok := strings.Cut(ext, "=")
		if !ok || strings.TrimSpace(name) != "chunk-signature" {
			return ErrSignature
		}
		c.sig = strings.TrimSpace(sig)
	}
	if size == 0 {
		if c.v != nil && !c.verifyChunk() {
			return ErrSignature
		}
		return c.finish()
	}
	c.left, c.inChunk = size, true
	return nil
}

func (c *Reader) verifyChunk() bool {
	want := sigv4.Sign(c.v.Key, sigv4.ChunkStringToSign(c.v.AmzDate, c.v.Scope, c.prev, hex.EncodeToString(c.h.Sum(nil))))
	c.h.Reset()
	if !sigv4.Equal(want, c.sig) {
		return false
	}
	c.prev = want
	return true
}

func (c *Reader) endChunk() error {
	line, err := c.readLine()
	if err == io.EOF {
		return io.ErrUnexpectedEOF
	}
	if err != nil {
		return err
	}
	if line != "" {
		return ErrFormat
	}
	c.inChunk = false
	if c.v != nil && !c.verifyChunk() {
		return ErrSignature
	}
	return nil
}

func (c *Reader) finish() error {
	c.done = true
	var canon strings.Builder
	trailerSig := ""
	for {
		line, err := c.readLine()
		if err == io.EOF || (err == nil && line == "") {
			break
		}
		if err != nil {
			return err
		}
		if !c.trailer {
			return ErrFormat
		}
		name, val, ok := strings.Cut(line, ":")
		if !ok {
			return ErrFormat
		}
		name, val = strings.ToLower(strings.TrimSpace(name)), strings.TrimSpace(val)
		if name == "x-amz-trailer-signature" {
			trailerSig = val
			continue
		}
		c.Trailers[name] = val
		canon.WriteString(name + ":" + val + "\n")
	}
	if c.v != nil && c.trailer {
		want := sigv4.Sign(c.v.Key, sigv4.TrailerStringToSign(c.v.AmzDate, c.v.Scope, c.prev, sigv4.HexSHA256(canon.String())))
		if trailerSig == "" || !sigv4.Equal(want, trailerSig) {
			return ErrSignature
		}
	}
	return nil
}
