// PB9 load: PUTs of 4 KiB objects from W workers (optionally paced to a target rate) and GETs of
// large objects, through minio-go. Env: BLOB_ENDPOINT, BLOB_KEY, BLOB_SECRET.
//
//	loadgen put  -workers 8 -seconds 20 -rate 500     (rate 0: as fast as possible)
//	loadgen get  -workers 8 -seconds 20 -objects 4 -size-mb 64
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"math/rand"
	"os"
	"sort"
	"sync"
	"sync/atomic"
	"time"

	"github.com/minio/minio-go/v7"
	"github.com/minio/minio-go/v7/pkg/credentials"

	"odyssey/blobstore-conformance/check"
)

func main() {
	mode := os.Args[1]
	fs := flag.NewFlagSet(mode, flag.ExitOnError)
	workers := fs.Int("workers", 8, "")
	seconds := fs.Int("seconds", 20, "")
	rate := fs.Int("rate", 0, "target requests per second in total (0: unpaced)")
	objects := fs.Int("objects", 4, "")
	sizeMB := fs.Int("size-mb", 64, "")
	bucket := fs.String("bucket", "load", "")
	fs.Parse(os.Args[2:])
	ctx := context.Background()
	c, err := minio.New(check.Env("BLOB_ENDPOINT"), &minio.Options{Creds: credentials.NewStaticV4(check.Env("BLOB_KEY"), check.Env("BLOB_SECRET"), "")})
	if err != nil {
		panic(err)
	}
	c.MakeBucket(ctx, *bucket, minio.MakeBucketOptions{})
	if mode == "get" {
		payload := make([]byte, *sizeMB<<20)
		rand.New(rand.NewSource(3)).Read(payload)
		for i := 0; i < *objects; i++ {
			payload[0] = byte(i)
			if _, err := c.PutObject(ctx, *bucket, fmt.Sprintf("big-%d", i), bytes.NewReader(payload), int64(len(payload)), minio.PutObjectOptions{}); err != nil {
				panic(err)
			}
		}
	}
	var ops, failures, bytesRead atomic.Int64
	var mu sync.Mutex
	var lat []time.Duration
	deadline := time.Now().Add(time.Duration(*seconds) * time.Second)
	var tick <-chan time.Time
	if *rate > 0 {
		t := time.NewTicker(time.Second / time.Duration(*rate))
		defer t.Stop()
		tick = t.C
	}
	started := time.Now()
	var wg sync.WaitGroup
	for w := 0; w < *workers; w++ {
		wg.Add(1)
		go func(w int) {
			defer wg.Done()
			body := make([]byte, 4096)
			rng := rand.New(rand.NewSource(int64(w)))
			for i := 0; time.Now().Before(deadline); i++ {
				if tick != nil {
					<-tick
				}
				t0 := time.Now()
				var err error
				if mode == "put" {
					rng.Read(body)
					_, err = c.PutObject(ctx, *bucket, fmt.Sprintf("w%d/%07d", w, i), bytes.NewReader(body), 4096, minio.PutObjectOptions{})
				} else {
					var obj *minio.Object
					obj, err = c.GetObject(ctx, *bucket, fmt.Sprintf("big-%d", rng.Intn(*objects)), minio.GetObjectOptions{})
					if err == nil {
						var n int64
						n, err = io.Copy(io.Discard, obj)
						bytesRead.Add(n)
						obj.Close()
					}
				}
				d := time.Since(t0)
				if err != nil {
					failures.Add(1)
					continue
				}
				ops.Add(1)
				mu.Lock()
				lat = append(lat, d)
				mu.Unlock()
			}
		}(w)
	}
	wg.Wait()
	elapsed := time.Since(started).Seconds()
	sort.Slice(lat, func(i, j int) bool { return lat[i] < lat[j] })
	pct := func(p float64) float64 {
		if len(lat) == 0 {
			return 0
		}
		return float64(lat[int(p*float64(len(lat)-1))].Microseconds()) / 1000
	}
	out := map[string]any{"mode": mode, "workers": *workers, "seconds": elapsed, "ops": ops.Load(), "failures": failures.Load(),
		"ops_per_sec": float64(ops.Load()) / elapsed, "p50_ms": pct(0.5), "p99_ms": pct(0.99), "target_rate": *rate}
	if mode == "get" {
		out["mb_per_sec"] = float64(bytesRead.Load()) / elapsed / (1 << 20)
	}
	enc, _ := json.Marshal(out)
	fmt.Println(string(enc))
}
