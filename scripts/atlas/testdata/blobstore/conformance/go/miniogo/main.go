// PB1 (and PB8's minio-go half): minio-go v7.0.80 against the store, every call schedgrid's
// fleet, pkg/artifact and schedctl make. Env: BLOB_ENDPOINT (host:port), BLOB_KEY, BLOB_SECRET
// (a key with every grant on pb1* and ckpt*).
package main

import (
	"bytes"
	"context"
	"crypto/md5"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"math/rand"
	"sort"
	"strings"
	"time"

	"github.com/minio/minio-go/v7"
	"github.com/minio/minio-go/v7/pkg/credentials"

	"odyssey/blobstore-conformance/check"
)

func main() {
	ctx := context.Background()
	s := &check.Suite{Client: "minio-go v7.0.80"}
	c, err := minio.New(check.Env("BLOB_ENDPOINT"), &minio.Options{
		Creds: credentials.NewStaticV4(check.Env("BLOB_KEY"), check.Env("BLOB_SECRET"), ""), Secure: false})
	if err != nil {
		panic(err)
	}
	const b, b2 = "pb1-go", "pb1-go-other"
	rng := rand.New(rand.NewSource(1))
	data := func(n int) []byte { d := make([]byte, n); rng.Read(d); return d }

	s.Run("MakeBucket", func() (string, error) {
		for _, name := range []string{b, b2} {
			if err := c.MakeBucket(ctx, name, minio.MakeBucketOptions{Region: "us-east-1"}); err != nil {
				return "", err
			}
		}
		err := c.MakeBucket(ctx, b, minio.MakeBucketOptions{})
		if minio.ToErrorResponse(err).Code != "BucketAlreadyOwnedByYou" {
			return "", check.Errorf("second MakeBucket: %v", err)
		}
		return "", nil
	})
	s.Run("BucketExists", func() (string, error) {
		ok, err := c.BucketExists(ctx, b)
		if err != nil || !ok {
			return "", check.Errorf("exists=%v err=%v", ok, err)
		}
		ok, err = c.BucketExists(ctx, "pb1-absent")
		if err != nil || ok {
			return "", check.Errorf("absent bucket: exists=%v err=%v", ok, err)
		}
		return "", nil
	})
	s.Run("GetBucketLocation", func() (string, error) {
		loc, err := c.GetBucketLocation(ctx, b)
		if err != nil || loc != "us-east-1" {
			return "", check.Errorf("location %q err %v", loc, err)
		}
		return loc, nil
	})
	small := data(1 << 20)
	s.Run("PutObject (streaming signature)", func() (string, error) {
		info, err := c.PutObject(ctx, b, "ckpt/shard-0", bytes.NewReader(small), int64(len(small)),
			minio.PutObjectOptions{ContentType: "application/x-ckpt", UserMetadata: map[string]string{"step": "9500", "run": "r1"}})
		if err != nil {
			return "", err
		}
		sum := md5.Sum(small)
		if info.ETag != hex.EncodeToString(sum[:]) {
			return "", check.Errorf("ETag %s", info.ETag)
		}
		return info.ETag, nil
	})
	big := data(40 << 20)
	s.Run("PutObject 40 MiB multipart (CRC32C part checksums)", func() (string, error) {
		info, err := c.PutObject(ctx, b, "ckpt/big", bytes.NewReader(big), int64(len(big)), minio.PutObjectOptions{})
		if err != nil {
			return "", err
		}
		if !strings.Contains(info.ETag, "-") {
			return "", check.Errorf("ETag %s is not a multipart ETag", info.ETag)
		}
		obj, err := c.GetObject(ctx, b, "ckpt/big", minio.GetObjectOptions{})
		if err != nil {
			return "", err
		}
		got, err := io.ReadAll(obj)
		if err != nil || !bytes.Equal(got, big) {
			return "", check.Errorf("read back %d bytes, err %v", len(got), err)
		}
		return fmt.Sprintf("ETag %s, checksum %s", info.ETag, info.ChecksumCRC32C), nil
	})
	s.Run("PutObject unknown size (streaming multipart)", func() (string, error) {
		payload := data(7 << 20)
		info, err := c.PutObject(ctx, b, "ckpt/unknown-size", bytes.NewReader(payload), -1, minio.PutObjectOptions{PartSize: 5 << 20})
		if err != nil {
			return "", err
		}
		st, err := c.StatObject(ctx, b, "ckpt/unknown-size", minio.StatObjectOptions{})
		if err != nil || st.Size != int64(len(payload)) {
			return "", check.Errorf("stat %v %v", st.Size, err)
		}
		return info.ETag, nil
	})
	s.Run("GetObject with a range", func() (string, error) {
		opts := minio.GetObjectOptions{}
		opts.SetRange(1000, 1999)
		obj, err := c.GetObject(ctx, b, "ckpt/big", opts)
		if err != nil {
			return "", err
		}
		got, err := io.ReadAll(obj)
		if err != nil || !bytes.Equal(got, big[1000:2000]) {
			return "", check.Errorf("range: %d bytes, err %v", len(got), err)
		}
		return "", nil
	})
	s.Run("StatObject", func() (string, error) {
		st, err := c.StatObject(ctx, b, "ckpt/shard-0", minio.StatObjectOptions{})
		if err != nil {
			return "", err
		}
		if st.Size != int64(len(small)) || st.ContentType != "application/x-ckpt" || st.UserMetadata["Step"] != "9500" {
			return "", check.Errorf("stat: size %d type %q meta %v", st.Size, st.ContentType, st.UserMetadata)
		}
		_, err = c.StatObject(ctx, b, "ckpt/absent", minio.StatObjectOptions{})
		if minio.ToErrorResponse(err).Code != "NoSuchKey" {
			return "", check.Errorf("absent: %v", err)
		}
		return "", nil
	})
	// 2,500 keys across pages, with keys that need URL encoding and the step_10000 trap.
	var keys []string
	for i := 0; i < 2480; i++ {
		keys = append(keys, fmt.Sprintf("many/k%05d", i))
	}
	keys = append(keys, "many/sp ace", "many/plus+sign", "many/ünïcödé", "many/q?mark&amp", "many/pct%41",
		"many/step_10000/shard-0", "many/step_9500/shard-0", "many/dir/a", "many/dir/b", "many/tab\tkey",
		"many/semi;colon", "many/star*", "many/~tilde", "many/=eq", "many/bang!", "many/at@", "many/comma,",
		"many/hash#", "many/dollar$", "many/paren()")
	s.Run("PutObject 2,500 keys", func() (string, error) {
		for _, k := range keys {
			if _, err := c.PutObject(ctx, b, k, bytes.NewReader([]byte(k)), int64(len(k)), minio.PutObjectOptions{}); err != nil {
				return "", fmt.Errorf("%q: %w", k, err)
			}
		}
		return fmt.Sprint(len(keys)), nil
	})
	s.Run("ListObjects V2 recursive across pages, byte order, url encoding", func() (string, error) {
		var got []string
		for o := range c.ListObjects(ctx, b, minio.ListObjectsOptions{Prefix: "many/", Recursive: true}) {
			if o.Err != nil {
				return "", o.Err
			}
			got = append(got, o.Key)
		}
		want := append([]string(nil), keys...)
		sort.Strings(want)
		if strings.Join(got, "\n") != strings.Join(want, "\n") {
			return "", check.Errorf("listed %d keys, want %d (first difference near %v)", len(got), len(want), firstDiff(got, want))
		}
		i9500, i10000 := indexOf(got, "many/step_9500/shard-0"), indexOf(got, "many/step_10000/shard-0")
		if i10000 > i9500 {
			return "", check.Errorf("step_10000 sorts after step_9500")
		}
		return fmt.Sprintf("%d keys", len(got)), nil
	})
	s.Run("ListObjects with delimiter and StartAfter", func() (string, error) {
		var objs, prefixes []string
		for o := range c.ListObjects(ctx, b, minio.ListObjectsOptions{Prefix: "many/", Recursive: false}) {
			if o.Err != nil {
				return "", o.Err
			}
			if strings.HasSuffix(o.Key, "/") {
				prefixes = append(prefixes, o.Key)
			} else {
				objs = append(objs, o.Key)
			}
		}
		if strings.Join(prefixes, ",") != "many/dir/,many/step_10000/,many/step_9500/" || len(objs) != len(keys)-4 {
			return "", check.Errorf("prefixes %v, %d objects", prefixes, len(objs))
		}
		n := 0
		for o := range c.ListObjects(ctx, b, minio.ListObjectsOptions{Prefix: "many/", Recursive: true, StartAfter: "many/k02470"}) {
			if o.Err != nil {
				return "", o.Err
			}
			n++
		}
		want := 0
		for _, k := range keys {
			if k > "many/k02470" {
				want++
			}
		}
		if n != want {
			return "", check.Errorf("StartAfter listed %d, want %d", n, want)
		}
		return "", nil
	})
	s.Run("CopyObject (same bucket, other bucket, REPLACE)", func() (string, error) {
		if _, err := c.CopyObject(ctx, minio.CopyDestOptions{Bucket: b, Object: "ckpt/copy"}, minio.CopySrcOptions{Bucket: b, Object: "ckpt/shard-0"}); err != nil {
			return "", err
		}
		if _, err := c.CopyObject(ctx, minio.CopyDestOptions{Bucket: b2, Object: "owned/shard-0", ReplaceMetadata: true,
			UserMetadata: map[string]string{"owner": "team-a"}}, minio.CopySrcOptions{Bucket: b, Object: "ckpt/shard-0"}); err != nil {
			return "", err
		}
		st, err := c.StatObject(ctx, b2, "owned/shard-0", minio.StatObjectOptions{})
		if err != nil || st.UserMetadata["Owner"] != "team-a" || st.UserMetadata["Step"] != "" || st.Size != int64(len(small)) {
			return "", check.Errorf("copy: %v %v", st.UserMetadata, err)
		}
		st, err = c.StatObject(ctx, b, "ckpt/copy", minio.StatObjectOptions{})
		if err != nil || st.UserMetadata["Step"] != "9500" {
			return "", check.Errorf("COPY directive lost metadata: %v %v", st.UserMetadata, err)
		}
		return "", nil
	})
	s.Run("conditional put: SetMatchETagExcept(\"*\") and a stale SetMatchETag (PB8)", func() (string, error) {
		opts := minio.PutObjectOptions{}
		opts.SetMatchETagExcept("*")
		_, err := c.PutObject(ctx, b, "ckpt/shard-0", bytes.NewReader([]byte("x")), 1, opts)
		if r := minio.ToErrorResponse(err); r.StatusCode != 412 {
			return "", check.Errorf("If-None-Match * on an existing key: %v (%d)", err, r.StatusCode)
		}
		if _, err := c.PutObject(ctx, b, "ckpt/created-once", bytes.NewReader([]byte("x")), 1, opts); err != nil {
			return "", check.Errorf("If-None-Match * on a new key: %v", err)
		}
		stale := minio.PutObjectOptions{}
		stale.SetMatchETag("00000000000000000000000000000000")
		_, err = c.PutObject(ctx, b, "ckpt/shard-0", bytes.NewReader([]byte("x")), 1, stale)
		if r := minio.ToErrorResponse(err); r.StatusCode != 412 {
			return "", check.Errorf("stale If-Match: %v (%d)", err, r.StatusCode)
		}
		return "412, 200, 412", nil
	})
	s.Run("last writer wins", func() (string, error) {
		for _, v := range []string{"first", "second"} {
			if _, err := c.PutObject(ctx, b, "ckpt/lww", strings.NewReader(v), int64(len(v)), minio.PutObjectOptions{}); err != nil {
				return "", err
			}
		}
		obj, _ := c.GetObject(ctx, b, "ckpt/lww", minio.GetObjectOptions{})
		got, err := io.ReadAll(obj)
		if err != nil || string(got) != "second" {
			return "", check.Errorf("got %q %v", got, err)
		}
		return "", nil
	})
	s.Run("RemoveObject and RemoveObjects", func() (string, error) {
		if err := c.RemoveObject(ctx, b, "ckpt/copy", minio.RemoveObjectOptions{}); err != nil {
			return "", err
		}
		if err := c.RemoveObject(ctx, b, "ckpt/never-existed", minio.RemoveObjectOptions{}); err != nil {
			return "", check.Errorf("a missing key: %v", err)
		}
		ch := make(chan minio.ObjectInfo, len(keys))
		for _, k := range keys {
			ch <- minio.ObjectInfo{Key: k}
		}
		close(ch)
		for e := range c.RemoveObjects(ctx, b, ch, minio.RemoveObjectsOptions{}) {
			return "", check.Errorf("%s: %v", e.ObjectName, e.Err)
		}
		n := 0
		for o := range c.ListObjects(ctx, b, minio.ListObjectsOptions{Prefix: "many/", Recursive: true}) {
			if o.Err != nil {
				return "", o.Err
			}
			n++
		}
		if n != 0 {
			return "", check.Errorf("%d keys left", n)
		}
		return fmt.Sprintf("%d keys in batches of 1,000", len(keys)), nil
	})
	s.Run("RemoveBucket", func() (string, error) {
		err := c.RemoveBucket(ctx, b2)
		if minio.ToErrorResponse(err).Code != "BucketNotEmpty" {
			return "", check.Errorf("non-empty: %v", err)
		}
		if err := c.RemoveObject(ctx, b2, "owned/shard-0", minio.RemoveObjectOptions{}); err != nil {
			return "", err
		}
		if err := c.RemoveBucket(ctx, b2); err != nil {
			return "", err
		}
		ok, _ := c.BucketExists(ctx, b2)
		if ok {
			return "", errors.New("still exists")
		}
		return "", nil
	})
	s.Run("clone bucket by MakeBucket (ckpt--rh-go)", func() (string, error) {
		started := time.Now()
		if err := c.MakeBucket(ctx, "ckpt--rh-go", minio.MakeBucketOptions{}); err != nil {
			return "", err
		}
		took := time.Since(started)
		n := 0
		for o := range c.ListObjects(ctx, "ckpt--rh-go", minio.ListObjectsOptions{Recursive: true}) {
			if o.Err != nil {
				return "", o.Err
			}
			n++
		}
		return fmt.Sprintf("%d objects, MakeBucket %s", n, took.Round(time.Microsecond)), nil
	})
	s.Run("byte-identical read of a seeded object", func() (string, error) {
		obj, err := c.GetObject(ctx, "ckpt", "run-000/step_10000/shard-0", minio.GetObjectOptions{})
		if err != nil {
			return "", err
		}
		got, err := io.ReadAll(obj)
		if err != nil {
			return "", err
		}
		st, _ := obj.Stat()
		sum := sha256.Sum256(got)
		return fmt.Sprintf("%d bytes, ETag %s, sha256 %s", len(got), st.ETag, hex.EncodeToString(sum[:8])), nil
	})
	s.Done()
}

func indexOf(list []string, k string) int {
	for i, v := range list {
		if v == k {
			return i
		}
	}
	return -1
}

func firstDiff(a, b []string) string {
	for i := range a {
		if i >= len(b) || a[i] != b[i] {
			return fmt.Sprintf("%d: %q", i, a[i])
		}
	}
	return "length"
}
