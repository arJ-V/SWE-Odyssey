package index

import (
	"fmt"
	"reflect"
	"testing"
	"time"
)

func bucketWith(keys ...string) *Bucket {
	b := NewBucket("b", time.Unix(0, 0), "")
	for i, k := range keys {
		b.Put(k, &Entry{Size: int64(i + 1), ETag: fmt.Sprint(i)})
	}
	return b
}

func names(r ListResult) []string {
	var out []string
	for _, it := range r.Contents {
		out = append(out, it.Key)
	}
	for _, p := range r.CommonPrefixes {
		out = append(out, p+"(prefix)")
	}
	return out
}

func TestByteOrder(t *testing.T) {
	b := bucketWith("step_9500", "step_10000", "Z", "a", "é", "step_950")
	got := names(b.List(ListParams{MaxKeys: 1000}))
	want := []string{"Z", "a", "step_10000", "step_950", "step_9500", "é"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("%v, want %v", got, want)
	}
}

func TestDelimiterAndPaging(t *testing.T) {
	b := bucketWith("a/1", "a/2", "a/3/x", "b", "c/1", "c/2", "d")
	got := names(b.List(ListParams{Delimiter: "/", MaxKeys: 1000}))
	if !reflect.DeepEqual(got, []string{"b", "d", "a/(prefix)", "c/(prefix)"}) {
		t.Fatalf("delimiter: %v", got)
	}
	got = names(b.List(ListParams{Prefix: "a/", Delimiter: "/", MaxKeys: 1000}))
	if !reflect.DeepEqual(got, []string{"a/1", "a/2", "a/3/(prefix)"}) {
		t.Fatalf("prefix a/: %v", got)
	}
	// Pages of one across common prefixes: every item exactly once, in order.
	var all []string
	token := ""
	for i := 0; i < 10; i++ {
		r := b.List(ListParams{Delimiter: "/", MaxKeys: 1, Token: token})
		all = append(all, names(r)...)
		if !r.Truncated {
			break
		}
		token = r.Last
	}
	if !reflect.DeepEqual(all, []string{"a/(prefix)", "b", "c/(prefix)", "d"}) {
		t.Fatalf("paged: %v", all)
	}
	got = names(b.List(ListParams{StartAfter: "b", MaxKeys: 1000}))
	if !reflect.DeepEqual(got, []string{"c/1", "c/2", "d"}) {
		t.Fatalf("start-after: %v", got)
	}
}

func TestPagingWithoutDelimiter(t *testing.T) {
	var keys []string
	for i := 0; i < 2500; i++ {
		keys = append(keys, fmt.Sprintf("k%05d", i))
	}
	b := bucketWith(keys...)
	seen, token, pages := 0, "", 0
	for {
		r := b.List(ListParams{MaxKeys: 1000, Token: token})
		pages++
		seen += len(r.Contents)
		if !r.Truncated {
			break
		}
		token = r.Last
	}
	if seen != 2500 || pages != 3 {
		t.Fatalf("seen %d in %d pages", seen, pages)
	}
}

func TestCloneIsIndependentAndDigest(t *testing.T) {
	b := bucketWith("x", "y")
	before := Digest([]*Bucket{b})
	c := b.Copy("b--rh", time.Unix(1, 0), "b")
	c.Put("z", &Entry{Size: 9})
	c.Delete("x")
	if b.Len() != 2 || b.Get("x") == nil || c.Len() != 2 || c.Bytes() != 2+9 {
		t.Fatalf("base %d, clone %d/%d", b.Len(), c.Len(), c.Bytes())
	}
	if Digest([]*Bucket{b}) != before {
		t.Fatal("a clone's writes changed its base")
	}
	if Digest([]*Bucket{b, c}) == before {
		t.Fatal("the digest ignores a bucket")
	}
	old := b.Put("x", &Entry{Size: 5, ETag: "new"})
	if old == nil || b.Bytes() != 5+2 {
		t.Fatalf("replace: %v %d", old, b.Bytes())
	}
}

func TestAppendSortedRefusesDisorder(t *testing.T) {
	b := NewBucket("b", time.Time{}, "")
	if err := b.AppendSorted("b", &Entry{}); err != nil {
		t.Fatal(err)
	}
	if err := b.AppendSorted("a", &Entry{}); err == nil {
		t.Fatal("accepted a key out of order")
	}
}
