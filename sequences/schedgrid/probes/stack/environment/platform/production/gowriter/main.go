// sg-ckpt-writer: the fleet's checkpoint writes for the schedgrid probe seed (P4), through the
// pinned minio-go v7.0.80 against the platform store in generator mode. The store's x-blob-time
// header (an object's LastModified in production history) is not something minio-go can send, so
// a RoundTripper adds it from the request's context, after minio-go has signed the request.
//
//	sg-ckpt-writer <endpoint> <access> <secret> <runs> <steps> <shards>
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"math/rand"
	"net/http"
	"os"
	"strconv"
	"sync"
	"time"

	"github.com/minio/minio-go/v7"
	"github.com/minio/minio-go/v7/pkg/credentials"
)

type blobTime struct{}

type withTime struct{ base http.RoundTripper }

func (t withTime) RoundTrip(r *http.Request) (*http.Response, error) {
	if v, ok := r.Context().Value(blobTime{}).(string); ok {
		r = r.Clone(r.Context())
		r.Header.Set("X-Blob-Time", v)
	}
	return t.base.RoundTrip(r)
}

func main() {
	runs, _ := strconv.Atoi(os.Args[4])
	steps, _ := strconv.Atoi(os.Args[5])
	shards, _ := strconv.Atoi(os.Args[6])
	cl, err := minio.New(os.Args[1], &minio.Options{Creds: credentials.NewStaticV4(os.Args[2], os.Args[3], ""),
		Secure: false, Region: "us-east-1", Transport: withTime{http.DefaultTransport}})
	if err != nil {
		panic(err)
	}
	epoch := time.Date(2026, 9, 1, 0, 0, 0, 0, time.UTC)
	type job struct {
		key  string
		data []byte
		meta map[string]string
		at   string
	}
	var jobs []job
	rng := rand.New(rand.NewSource(20261130))
	for r := 0; r < runs; r++ {
		for s := 0; s < steps; s++ {
			step := 500 * (s + 1) // includes step_9500 and step_10000 (byte order != numeric order)
			for k := 0; k < shards; k++ {
				size := 2048 + rng.Intn(7000)
				data := make([]byte, size)
				rng.Read(data)
				sum := sha256.Sum256(data)
				at := epoch.Add(time.Duration(r*steps*shards+s*shards+k) * 17 * time.Minute)
				jobs = append(jobs, job{fmt.Sprintf("run-%04d/step_%d/shard-%d.pt", r, step, k), data,
					map[string]string{"sg-job": fmt.Sprintf("J-%05d", 1000+r), "sg-attempt": strconv.Itoa(1 + r%3),
						"sg-sha256": hex.EncodeToString(sum[:])}, at.Format("2006-01-02T15:04:05.000Z")})
			}
		}
	}
	var wg sync.WaitGroup
	ch := make(chan job)
	errs := make(chan error, 8)
	for w := 0; w < 8; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for j := range ch {
				ctx := context.WithValue(context.Background(), blobTime{}, j.at)
				_, err := cl.PutObject(ctx, "ckpt", j.key, bytes.NewReader(j.data), int64(len(j.data)),
					minio.PutObjectOptions{ContentType: "application/octet-stream", UserMetadata: j.meta})
				if err != nil {
					select {
					case errs <- fmt.Errorf("%s: %w", j.key, err):
					default:
					}
				}
			}
		}()
	}
	for _, j := range jobs {
		ch <- j
	}
	close(ch)
	wg.Wait()
	select {
	case err := <-errs:
		panic(err)
	default:
	}
	fmt.Printf("sg-ckpt-writer: %d objects through minio-go\n", len(jobs))
}
