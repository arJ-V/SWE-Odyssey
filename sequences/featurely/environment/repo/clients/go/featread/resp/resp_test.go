package resp

import (
	"bufio"
	"context"
	"errors"
	"net"
	"strconv"
	"strings"
	"testing"
	"time"
)

// server answers commands on the far end of a net.Pipe with a handler, and records what it got.
type server struct {
	got    [][]string
	handle func(args []string) string
}

func (s *server) serve(t *testing.T, nc net.Conn) {
	t.Helper()
	r := bufio.NewReader(nc)
	for {
		reply, err := readReply(r)
		if err != nil {
			return
		}
		args := make([]string, len(reply.Array))
		for i, a := range reply.Array {
			args[i] = string(a.Bulk)
		}
		s.got = append(s.got, args)
		if _, err := nc.Write([]byte(s.handle(args))); err != nil {
			return
		}
	}
}

func pipe(t *testing.T, handle func([]string) string) (*Conn, *server) {
	t.Helper()
	client, far := net.Pipe()
	s := &server{handle: handle}
	go s.serve(t, far)
	t.Cleanup(func() { client.Close(); far.Close() })
	return NewConn(client, time.Second), s
}

func bulk(s string) string { return "$" + strconv.Itoa(len(s)) + "\r\n" + s + "\r\n" }

func TestParseURL(t *testing.T) {
	cases := []struct {
		url  string
		want Options
	}{
		{"redis://builder:s3cret@redis:6379/0", Options{Addr: "redis:6379", Username: "builder", Password: "s3cret"}},
		{"redis://builder:s3cret@redis:6380/28", Options{Addr: "redis:6380", Username: "builder", Password: "s3cret", DB: 28}},
		{"redis://onlypass@localhost", Options{Addr: "localhost:6379", Password: "onlypass"}},
		{"redis://localhost:7000?db=3", Options{Addr: "localhost:7000", DB: 3}},
		{"redis://u:p%40ss@h:1/2\n", Options{Addr: "h:1", Username: "u", Password: "p@ss", DB: 2}},
	}
	for _, c := range cases {
		got, err := ParseURL(c.url)
		if err != nil || got != c.want {
			t.Errorf("%q: %+v %v", c.url, got, err)
		}
	}
	for _, bad := range []string{"http://h", "redis://h/x", "redis://h/-1", "redis://h?db=x"} {
		if _, err := ParseURL(bad); err == nil {
			t.Errorf("%q accepted", bad)
		}
	}
}

func TestDoAndKinds(t *testing.T) {
	c, s := pipe(t, func(args []string) string {
		switch args[0] {
		case "PING":
			return "+PONG\r\n"
		case "INCR":
			return ":-7\r\n"
		case "GET":
			if args[1] == "missing" {
				return "$-1\r\n"
			}
			return bulk("a\r\nb")
		case "HMGET":
			return "*3\r\n" + bulk("I") + "$-1\r\n" + bulk("")
		}
		return "-ERR unknown command '" + args[0] + "'\r\n"
	})
	ctx := context.Background()
	if r, err := c.Do(ctx, "PING"); err != nil || r.Kind != KindSimple || r.Str != "PONG" {
		t.Fatal(r, err)
	}
	if r, err := c.Do(ctx, "INCR", "k"); err != nil || r.Int != -7 {
		t.Fatal(r, err)
	}
	if v, ok, err := c.Get(ctx, "k"); err != nil || !ok || string(v) != "a\r\nb" {
		t.Fatal(v, ok, err)
	}
	if v, ok, err := c.Get(ctx, "missing"); err != nil || ok || v != nil {
		t.Fatal(v, ok, err)
	}
	r, err := c.Do(ctx, HMGetCmd("h", "a", "b", "c")...)
	if err != nil {
		t.Fatal(err)
	}
	vals, err := Bulks(r)
	if err != nil || len(vals) != 3 || string(vals[0]) != "I" || vals[1] != nil || vals[2] == nil || len(vals[2]) != 0 {
		t.Fatalf("%q %v", vals, err)
	}
	_, err = c.Do(ctx, "FLUSHALL")
	var redisErr *Error
	if !errors.As(err, &redisErr) || !strings.Contains(redisErr.Message, "unknown command") {
		t.Fatal(err)
	}
	if c.Err() != nil {
		t.Fatal("an error reply does not break the connection")
	}
	if got := strings.Join(s.got[len(s.got)-2], " "); got != "HMGET h a b c" {
		t.Fatal(got)
	}
}

func TestPipelineKeepsOrderAndErrors(t *testing.T) {
	c, s := pipe(t, func(args []string) string {
		if args[1] == "bad" {
			return "-WRONGTYPE Operation against a key holding the wrong kind of value\r\n"
		}
		return bulk(args[1])
	})
	replies, err := c.Pipeline(context.Background(), [][]string{{"GET", "one"}, {"GET", "bad"}, {"GET", "three"}})
	if err != nil {
		t.Fatal(err)
	}
	if string(replies[0].Bulk) != "one" || replies[1].Kind != KindError || string(replies[2].Bulk) != "three" {
		t.Fatalf("%+v", replies)
	}
	if len(s.got) != 3 {
		t.Fatal(s.got)
	}
}

func TestHGetAllAndScan(t *testing.T) {
	c, _ := pipe(t, func(args []string) string {
		switch args[0] {
		case "HGETALL":
			return "*4\r\n" + bulk("f1") + bulk("v1") + bulk("_ts") + bulk("I\x00\x00\x00\x00\x00\x00\x00\x01")
		case "SCAN":
			if args[1] == "0" {
				return "*2\r\n" + bulk("17") + "*2\r\n" + bulk("fl:v:a") + bulk("fl:v:b")
			}
			return "*2\r\n" + bulk("0") + "*0\r\n"
		}
		return "-ERR\r\n"
	})
	ctx := context.Background()
	h, err := c.HGetAll(ctx, "k")
	if err != nil || string(h["f1"]) != "v1" || len(h["_ts"]) != 9 {
		t.Fatal(h, err)
	}
	next, keys, err := c.Scan(ctx, "0", "fl:v:*", 100)
	if err != nil || next != "17" || strings.Join(keys, ",") != "fl:v:a,fl:v:b" {
		t.Fatal(next, keys, err)
	}
	next, keys, err = c.Scan(ctx, next, "fl:v:*", 100)
	if err != nil || next != "0" || len(keys) != 0 {
		t.Fatal(next, keys, err)
	}
}

func TestProtocolErrorBreaksTheConnection(t *testing.T) {
	c, _ := pipe(t, func(args []string) string { return "?what\r\n" })
	if _, err := c.Do(context.Background(), "PING"); !errors.Is(err, ErrProtocol) {
		t.Fatal(err)
	}
	if _, err := c.Do(context.Background(), "PING"); c.Err() == nil || err == nil {
		t.Fatal("a broken connection stays broken")
	}
}

func TestTimeoutAndCancel(t *testing.T) {
	client, far := net.Pipe()
	defer far.Close()
	go func() { // reads and never answers
		buf := make([]byte, 1024)
		for {
			if _, err := far.Read(buf); err != nil {
				return
			}
		}
	}()
	c := NewConn(client, 50*time.Millisecond)
	start := time.Now()
	if _, err := c.Do(context.Background(), "PING"); err == nil {
		t.Fatal("no answer is an error")
	}
	if time.Since(start) > 2*time.Second {
		t.Fatal("the timeout was not applied")
	}

	client2, far2 := net.Pipe()
	defer far2.Close()
	go func() {
		buf := make([]byte, 1024)
		for {
			if _, err := far2.Read(buf); err != nil {
				return
			}
		}
	}()
	c2 := NewConn(client2, time.Minute)
	ctx, cancel := context.WithCancel(context.Background())
	time.AfterFunc(30*time.Millisecond, cancel)
	if _, err := c2.Do(ctx, "PING"); !errors.Is(err, context.Canceled) {
		t.Fatalf("cancel: %v", err)
	}
}

func TestDialAuthAndSelect(t *testing.T) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Skip("no loopback listener:", err)
	}
	defer ln.Close()
	s := &server{handle: func(args []string) string {
		if args[0] == "AUTH" && (len(args) != 3 || args[2] != "pw") {
			return "-WRONGPASS invalid username-password pair\r\n"
		}
		return "+OK\r\n"
	}}
	go func() {
		for {
			nc, err := ln.Accept()
			if err != nil {
				return
			}
			go s.serve(t, nc)
		}
	}()
	ctx := context.Background()
	c, err := DialURL(ctx, "redis://reader:pw@"+ln.Addr().String()+"/5")
	if err != nil {
		t.Fatal(err)
	}
	c.Close()
	if got := s.got[0][0] + " " + s.got[0][1] + " " + s.got[1][0] + " " + s.got[1][1]; got != "AUTH reader SELECT 5" {
		t.Fatal(s.got)
	}
	if _, err := DialURL(ctx, "redis://reader:nope@"+ln.Addr().String()); err == nil {
		t.Fatal("a wrong password is refused")
	}
}
