// Command blobstore is the platform's S3-subset object store (docs/design/PLATFORM-BLOBSTORE.md).
//
//	blobstore serve --seed /seed --data /data --keys /run/blob/keys.json --listen :9000
//	blobstore serve --generator [--seed DIR] --data DIR --listen :9000   (admin key from BLOBSTORE_ADMIN_KEY=id:secret)
//	blobstore health [--url http://127.0.0.1:9000/_blob/ready]     exit 0 when the store answers ready
//	blobstore reset [--socket /run/blob/admin.sock] [--keep-keys]  restore the seed in place (inside the container)
//	blobstore seed check DIR                                       verify a seed (fails a build on any defect)
//	blobstore seed digest DIR                                      print a seed's digest
//	blobstore version
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"runtime/debug"
	"strings"
	"syscall"
	"time"

	"odyssey/blobstore/internal/index"
	"odyssey/blobstore/internal/s3api"
	"odyssey/blobstore/internal/seed"
)

const version = "odyssey-blobstore 1.0.0"

func main() {
	log.SetFlags(0)
	log.SetPrefix("blobstore: ")
	if len(os.Args) < 2 {
		usage()
	}
	var err error
	switch os.Args[1] {
	case "serve":
		err = serve(os.Args[2:])
	case "health":
		err = health(os.Args[2:])
	case "reset":
		err = reset(os.Args[2:])
	case "seed":
		err = seedCmd(os.Args[2:])
	case "version":
		fmt.Println(version)
	default:
		usage()
	}
	if err != nil {
		log.Print(err)
		os.Exit(1)
	}
}

func usage() {
	fmt.Fprintln(os.Stderr, "usage: blobstore serve|health|reset|seed check DIR|seed digest DIR|version")
	os.Exit(2)
}

func serve(args []string) error {
	fs := flag.NewFlagSet("serve", flag.ExitOnError)
	seedDir := fs.String("seed", "", "the read-only seed directory")
	dataDir := fs.String("data", "/data", "the writable data directory (tmpfs)")
	keys := fs.String("keys", "/run/blob/keys.json", "the keys file, reloaded on SIGHUP")
	listen := fs.String("listen", ":9000", "listen address")
	adminSock := fs.String("admin-socket", "", "the control socket (default: admin.sock beside the keys file)")
	budget := fs.Int64("data-budget", 0, "bytes the data directory may hold (0: its file system's size less 4 MiB)")
	generator := fs.Bool("generator", false, "generator mode: an admin key, x-blob-time, snapshots")
	epoch := fs.String("epoch", "2026-01-01T00:00:00.000Z", "generator mode without a seed: the logical clock's epoch")
	capacity := fs.Int64("capacity", 0, "generator mode without a seed: the advisory capacity in bytes")
	fs.Parse(args)

	cfg := s3api.Config{SeedDir: *seedDir, DataDir: *dataDir, KeysPath: *keys, Budget: *budget, Generator: *generator,
		Capacity: *capacity}
	if *generator {
		id, secret, ok := strings.Cut(os.Getenv("BLOBSTORE_ADMIN_KEY"), ":")
		if !ok || id == "" || len(secret) < 8 {
			return errors.New("generator mode needs BLOBSTORE_ADMIN_KEY=<id>:<secret of 8 or more characters>")
		}
		cfg.AdminKey = &seed.Key{AccessKey: id, Secret: secret}
		t, err := index.ParseTime(*epoch)
		if err != nil {
			return fmt.Errorf("--epoch: %w", err)
		}
		cfg.Epoch = t
	} else if os.Getenv("BLOBSTORE_ADMIN_KEY") != "" {
		return errors.New("BLOBSTORE_ADMIN_KEY is set outside generator mode: a sequence image has no admin key")
	}
	if os.Getenv("GOMEMLIMIT") == "" {
		// A soft limit: the collector works harder near it, so the index's garbage does not push
		// the resident set far past it (PB9). Live data above it is still served.
		debug.SetMemoryLimit(96 << 20)
	}
	started := time.Now()
	s, err := s3api.New(cfg)
	if err != nil {
		return err
	}
	ln, err := net.Listen("tcp", *listen)
	if err != nil {
		return err
	}
	var handler http.Handler = s
	if os.Getenv("BLOBSTORE_LOG_REQUESTS") == "1" {
		handler = logRequests(s)
	}
	srv := &http.Server{Handler: handler, ReadHeaderTimeout: 30 * time.Second, IdleTimeout: 120 * time.Second, MaxHeaderBytes: 1 << 20,
		ErrorLog: log.New(io.Discard, "", 0)}
	go func() {
		if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Fatal(err)
		}
	}()
	sock := *adminSock
	if sock == "" && *keys != "" {
		sock = filepath.Join(filepath.Dir(*keys), "admin.sock")
	}
	if sock != "" {
		os.Remove(sock)
		old := syscall.Umask(0o077)
		al, err := net.Listen("unix", sock)
		syscall.Umask(old)
		if err != nil {
			log.Printf("control socket %s: %v (reset by restart only)", sock, err)
		} else {
			go http.Serve(al, s.AdminHandler())
		}
	}
	log.Printf("ready on %s in %s (seed digest %s)", *listen, time.Since(started).Round(time.Millisecond), s.SeedDigest()[:16])

	sig := make(chan os.Signal, 4)
	signal.Notify(sig, syscall.SIGHUP, syscall.SIGTERM, syscall.SIGINT)
	for got := range sig {
		if got == syscall.SIGHUP {
			if err := s.ReloadKeys(); err != nil {
				log.Printf("keys reload failed: %v (the previous keys stay)", err)
			}
			continue
		}
		// PID 1 in a container: exit promptly so a restart is fast. Nothing needs flushing.
		ctx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
		srv.Shutdown(ctx)
		cancel()
		if sock != "" {
			os.Remove(sock)
		}
		return nil
	}
	return nil
}

type statusWriter struct {
	http.ResponseWriter
	status int
}

func (w *statusWriter) WriteHeader(code int) {
	w.status = code
	w.ResponseWriter.WriteHeader(code)
}

// logRequests (BLOBSTORE_LOG_REQUESTS=1, for probes) logs each request's method, path, query,
// payload mode and status; never a header value that could carry a secret.
func logRequests(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		sw := &statusWriter{ResponseWriter: w, status: http.StatusOK}
		next.ServeHTTP(sw, r)
		mode := r.Header.Get("X-Amz-Content-Sha256")
		if len(mode) == 64 {
			mode = "sha256"
		}
		var sums []string
		for name := range r.Header {
			if l := strings.ToLower(name); strings.HasPrefix(l, "x-amz-checksum-") || l == "content-md5" || l == "x-amz-trailer" {
				sums = append(sums, l)
			}
		}
		log.Printf("request %s %s?%s payload=%s digests=%s status=%d", r.Method, r.URL.Path, r.URL.RawQuery, mode,
			strings.Join(sums, ","), sw.status)
	})
}

func health(args []string) error {
	fs := flag.NewFlagSet("health", flag.ExitOnError)
	url := fs.String("url", "http://127.0.0.1:9000/_blob/ready", "the readiness URL")
	fs.Parse(args)
	client := &http.Client{Timeout: 2 * time.Second}
	resp, err := client.Get(*url)
	if err != nil {
		return err
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("not ready: %s", resp.Status)
	}
	return nil
}

func reset(args []string) error {
	fs := flag.NewFlagSet("reset", flag.ExitOnError)
	sock := fs.String("socket", "/run/blob/admin.sock", "the store's control socket")
	keep := fs.Bool("keep-keys", false, "keep the keys loaded from the keys file (a restart drops them)")
	fs.Parse(args)
	client := &http.Client{Timeout: 60 * time.Second, Transport: &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return (&net.Dialer{}).DialContext(ctx, "unix", *sock)
		}}}
	url := "http://blobstore/reset"
	if *keep {
		url += "?keep_keys=1"
	}
	resp, err := client.Post(url, "application/json", nil)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	os.Stdout.Write(body)
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("reset failed: %s", resp.Status)
	}
	return nil
}

func seedCmd(args []string) error {
	if len(args) != 2 || (args[0] != "check" && args[0] != "digest") {
		usage()
	}
	dir := args[1]
	st, err := seed.ReadStore(dir)
	if err != nil {
		return err
	}
	buckets := map[string]*index.Bucket{}
	for _, b := range st.Buckets {
		t, err := index.ParseTime(b.Created)
		if err != nil {
			return err
		}
		buckets[b.Name] = index.NewBucket(b.Name, t, "")
	}
	var objects []seed.Object
	var total int64
	err = seed.ReadObjects(dir, func(o seed.Object) error {
		b := buckets[o.Bucket]
		if b == nil {
			return fmt.Errorf("bucket %s is not in store.json", o.Bucket)
		}
		t, err := index.ParseTime(o.LastModified)
		if err != nil {
			return err
		}
		ct := o.ContentType
		if ct == "" {
			ct = "binary/octet-stream"
		}
		objects = append(objects, o)
		total += o.Size
		return b.AppendSorted(o.Key, &index.Entry{Size: o.Size, ETag: o.ETag, MD5: o.MD5, SHA256: o.SHA256,
			ContentType: ct, Meta: o.Meta, LastModified: t})
	})
	if err != nil {
		return err
	}
	list := make([]*index.Bucket, 0, len(buckets))
	for _, b := range buckets {
		list = append(list, b)
	}
	digest := index.Digest(list)
	if args[0] == "digest" {
		fmt.Println(digest)
		return nil
	}
	var problems []string
	if digest != st.Digest {
		problems = append(problems, fmt.Sprintf("digest %s, store.json records %s", digest, st.Digest))
	}
	if st.Objects != len(objects) || st.Bytes != total {
		problems = append(problems, fmt.Sprintf("store.json records %d objects / %d bytes; objects.jsonl has %d / %d",
			st.Objects, st.Bytes, len(objects), total))
	}
	if err := seed.CheckContent(dir, objects); err != nil {
		problems = append(problems, err.Error())
	}
	if len(problems) > 0 {
		return errors.New("seed check failed: " + strings.Join(problems, "; "))
	}
	out, _ := json.Marshal(map[string]any{"ok": true, "objects": len(objects), "bytes": total, "digest": digest})
	fmt.Println(string(out))
	return nil
}
