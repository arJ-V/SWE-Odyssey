// aws-sdk-go-v2 (S3 client, path style) against the store: the same operations as PB1, with the
// SDK's default checksum behaviour. Env: BLOB_URL (http://host:port), BLOB_KEY, BLOB_SECRET.
package main

import (
	"bytes"
	"context"
	"crypto/md5"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"math/rand"
	"strings"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/feature/s3/manager"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/aws/aws-sdk-go-v2/service/s3/types"
	"github.com/aws/smithy-go"

	"odyssey/blobstore-conformance/check"
)

func code(err error) string {
	var ae smithy.APIError
	if errors.As(err, &ae) {
		return ae.ErrorCode()
	}
	if err != nil {
		return err.Error()
	}
	return ""
}

func main() {
	ctx := context.Background()
	s := &check.Suite{Client: "aws-sdk-go-v2"}
	cfg := aws.Config{Region: "us-east-1", Credentials: credentials.NewStaticCredentialsProvider(check.Env("BLOB_KEY"), check.Env("BLOB_SECRET"), "")}
	c := s3.NewFromConfig(cfg, func(o *s3.Options) {
		o.BaseEndpoint = aws.String(check.Env("BLOB_URL"))
		o.UsePathStyle = true
	})
	b := aws.String("pb-awsv2")
	rng := rand.New(rand.NewSource(2))
	data := func(n int) []byte { d := make([]byte, n); rng.Read(d); return d }

	s.Run("CreateBucket, HeadBucket, ListBuckets, GetBucketLocation", func() (string, error) {
		if _, err := c.CreateBucket(ctx, &s3.CreateBucketInput{Bucket: b}); err != nil {
			return "", err
		}
		if _, err := c.HeadBucket(ctx, &s3.HeadBucketInput{Bucket: b}); err != nil {
			return "", err
		}
		lb, err := c.ListBuckets(ctx, &s3.ListBucketsInput{})
		if err != nil {
			return "", err
		}
		loc, err := c.GetBucketLocation(ctx, &s3.GetBucketLocationInput{Bucket: b})
		if err != nil || loc.LocationConstraint != "" {
			return "", check.Errorf("location %v %v", loc, err)
		}
		return fmt.Sprintf("%d buckets", len(lb.Buckets)), nil
	})
	small := data(256 << 10)
	s.Run("PutObject (SDK default checksum)", func() (string, error) {
		out, err := c.PutObject(ctx, &s3.PutObjectInput{Bucket: b, Key: aws.String("dir/a b+c"), Body: bytes.NewReader(small),
			ContentType: aws.String("application/x-test"), Metadata: map[string]string{"kind": "shard"}})
		if err != nil {
			return "", err
		}
		sum := md5.Sum(small)
		if strings.Trim(aws.ToString(out.ETag), `"`) != hex.EncodeToString(sum[:]) {
			return "", check.Errorf("ETag %s", aws.ToString(out.ETag))
		}
		return fmt.Sprintf("crc32=%s crc64nvme=%s", aws.ToString(out.ChecksumCRC32), aws.ToString(out.ChecksumCRC64NVME)), nil
	})
	for _, alg := range []types.ChecksumAlgorithm{types.ChecksumAlgorithmCrc32c, types.ChecksumAlgorithmSha256, types.ChecksumAlgorithmCrc64nvme} {
		alg := alg
		s.Run("PutObject ChecksumAlgorithm="+string(alg), func() (string, error) {
			_, err := c.PutObject(ctx, &s3.PutObjectInput{Bucket: b, Key: aws.String("sum/" + string(alg)), Body: bytes.NewReader(small), ChecksumAlgorithm: alg})
			return "", err
		})
	}
	s.Run("GetObject full (ChecksumMode ENABLED) and a range", func() (string, error) {
		out, err := c.GetObject(ctx, &s3.GetObjectInput{Bucket: b, Key: aws.String("sum/CRC32C"), ChecksumMode: types.ChecksumModeEnabled})
		if err != nil {
			return "", err
		}
		got, err := io.ReadAll(out.Body)
		if err != nil || !bytes.Equal(got, small) {
			return "", check.Errorf("full read: %d %v", len(got), err)
		}
		r, err := c.GetObject(ctx, &s3.GetObjectInput{Bucket: b, Key: aws.String("dir/a b+c"), Range: aws.String("bytes=10-19")})
		if err != nil {
			return "", err
		}
		got, _ = io.ReadAll(r.Body)
		if !bytes.Equal(got, small[10:20]) || aws.ToString(r.ContentRange) != fmt.Sprintf("bytes 10-19/%d", len(small)) {
			return "", check.Errorf("range %q", aws.ToString(r.ContentRange))
		}
		return "checksum " + aws.ToString(out.ChecksumCRC32C), nil
	})
	s.Run("HeadObject", func() (string, error) {
		h, err := c.HeadObject(ctx, &s3.HeadObjectInput{Bucket: b, Key: aws.String("dir/a b+c")})
		if err != nil || aws.ToInt64(h.ContentLength) != int64(len(small)) || h.Metadata["kind"] != "shard" {
			return "", check.Errorf("head %v %v", h, err)
		}
		_, err = c.HeadObject(ctx, &s3.HeadObjectInput{Bucket: b, Key: aws.String("absent")})
		var nf *types.NotFound
		if !errors.As(err, &nf) {
			return "", check.Errorf("absent: %v", err)
		}
		return "", nil
	})
	s.Run("ListObjectsV2 paginator with delimiter", func() (string, error) {
		for i := 0; i < 1205; i++ {
			k := fmt.Sprintf("list/%04d", i)
			if _, err := c.PutObject(ctx, &s3.PutObjectInput{Bucket: b, Key: aws.String(k), Body: strings.NewReader(k)}); err != nil {
				return "", err
			}
		}
		p := s3.NewListObjectsV2Paginator(c, &s3.ListObjectsV2Input{Bucket: b, Prefix: aws.String("list/")})
		n, pages := 0, 0
		for p.HasMorePages() {
			page, err := p.NextPage(ctx)
			if err != nil {
				return "", err
			}
			n += len(page.Contents)
			pages++
		}
		d, err := c.ListObjectsV2(ctx, &s3.ListObjectsV2Input{Bucket: b, Delimiter: aws.String("/")})
		if err != nil {
			return "", err
		}
		if n != 1205 || pages != 2 || len(d.CommonPrefixes) != 3 {
			return "", check.Errorf("%d keys in %d pages; %d prefixes", n, pages, len(d.CommonPrefixes))
		}
		return "", nil
	})
	s.Run("CopyObject REPLACE", func() (string, error) {
		_, err := c.CopyObject(ctx, &s3.CopyObjectInput{Bucket: b, Key: aws.String("copy"), CopySource: aws.String("pb-awsv2/dir/a%20b%2Bc"),
			MetadataDirective: types.MetadataDirectiveReplace, Metadata: map[string]string{"owner": "x"}})
		if err != nil {
			return "", err
		}
		h, err := c.HeadObject(ctx, &s3.HeadObjectInput{Bucket: b, Key: aws.String("copy")})
		if err != nil || h.Metadata["owner"] != "x" || h.Metadata["kind"] != "" {
			return "", check.Errorf("copy meta %v %v", h.Metadata, err)
		}
		return "", nil
	})
	big := data(12 << 20)
	s.Run("multipart upload (manager.Uploader, 5 MiB parts)", func() (string, error) {
		up := manager.NewUploader(c, func(u *manager.Uploader) { u.PartSize = 5 << 20 })
		out, err := up.Upload(ctx, &s3.PutObjectInput{Bucket: b, Key: aws.String("big"), Body: bytes.NewReader(big)})
		if err != nil {
			return "", err
		}
		g, err := c.GetObject(ctx, &s3.GetObjectInput{Bucket: b, Key: aws.String("big")})
		if err != nil {
			return "", err
		}
		got, _ := io.ReadAll(g.Body)
		if !bytes.Equal(got, big) || !strings.HasSuffix(aws.ToString(out.ETag), `-3"`) {
			return "", check.Errorf("ETag %s, %d bytes", aws.ToString(out.ETag), len(got))
		}
		return aws.ToString(out.ETag), nil
	})
	s.Run("conditional put IfNoneMatch=*", func() (string, error) {
		_, err := c.PutObject(ctx, &s3.PutObjectInput{Bucket: b, Key: aws.String("copy"), Body: strings.NewReader("x"), IfNoneMatch: aws.String("*")})
		if code(err) != "PreconditionFailed" {
			return "", check.Errorf("existing key: %v", err)
		}
		_, err = c.PutObject(ctx, &s3.PutObjectInput{Bucket: b, Key: aws.String("new-once"), Body: strings.NewReader("x"), IfNoneMatch: aws.String("*")})
		return "", err
	})
	s.Run("DeleteObject, DeleteObjects, DeleteBucket", func() (string, error) {
		if _, err := c.DeleteObject(ctx, &s3.DeleteObjectInput{Bucket: b, Key: aws.String("copy")}); err != nil {
			return "", err
		}
		for {
			l, err := c.ListObjectsV2(ctx, &s3.ListObjectsV2Input{Bucket: b})
			if err != nil {
				return "", err
			}
			if len(l.Contents) == 0 {
				break
			}
			var ids []types.ObjectIdentifier
			for _, o := range l.Contents {
				ids = append(ids, types.ObjectIdentifier{Key: o.Key})
			}
			out, err := c.DeleteObjects(ctx, &s3.DeleteObjectsInput{Bucket: b, Delete: &types.Delete{Objects: ids, Quiet: aws.Bool(true)}})
			if err != nil || len(out.Errors) > 0 {
				return "", check.Errorf("DeleteObjects: %v %v", err, out)
			}
		}
		_, err := c.DeleteBucket(ctx, &s3.DeleteBucketInput{Bucket: b})
		return "", err
	})
	s.Done()
}
