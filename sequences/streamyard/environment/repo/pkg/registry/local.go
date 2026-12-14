package registry

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/hamba/avro/v2"

	"streamyard/pkg/topics"
)

// The layout of the repository's contracts (ADR 0001):
//
//	schemas/<subject>/vN.avsc                 every version of a subject this team owns, in order
//	schemas/consumers/<subject>.reader.avsc   our reader of a topic another team owns (never registered)
//	schemas/registry.lock                     subject, version and fingerprint of each file
const (
	SchemasDir = "schemas"
	ReadersDir = "schemas/consumers"
	LockPath   = "schemas/registry.lock"
)

var versionFile = regexp.MustCompile(`^v([0-9]+)\.avsc$`)

// LocalVersion is one schema file.
type LocalVersion struct {
	Subject string
	Version int // 0 for a reader schema
	Path    string
	Text    string
}

// Fingerprint is the sha256 of a schema's parsing canonical form, as the lock records it.
func Fingerprint(text string) (string, error) {
	s, err := avro.ParseWithCache(text, "", &avro.SchemaCache{})
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256([]byte(s.String()))
	return "sha256:" + hex.EncodeToString(sum[:]), nil
}

// LocalSubjects returns every owned subject's versions, in version order, by subject.
func LocalSubjects(root string) (map[string][]LocalVersion, error) {
	out := map[string][]LocalVersion{}
	entries, err := os.ReadDir(filepath.Join(root, SchemasDir))
	if err != nil {
		return nil, err
	}
	for _, e := range entries {
		if !e.IsDir() || e.Name() == "consumers" {
			continue
		}
		subject := e.Name()
		files, err := os.ReadDir(filepath.Join(root, SchemasDir, subject))
		if err != nil {
			return nil, err
		}
		for _, f := range files {
			m := versionFile.FindStringSubmatch(f.Name())
			if m == nil {
				continue
			}
			n, _ := strconv.Atoi(m[1])
			rel := filepath.Join(SchemasDir, subject, f.Name())
			text, err := os.ReadFile(filepath.Join(root, rel))
			if err != nil {
				return nil, err
			}
			out[subject] = append(out[subject], LocalVersion{Subject: subject, Version: n, Path: rel, Text: string(text)})
		}
		sort.Slice(out[subject], func(i, j int) bool { return out[subject][i].Version < out[subject][j].Version })
		for i, v := range out[subject] {
			if v.Version != i+1 {
				return nil, fmt.Errorf("%s: versions must be v1..vN with no gap (found v%d after v%d)", filepath.Join(SchemasDir, subject), v.Version, i)
			}
		}
	}
	return out, nil
}

// Readers returns the reader schemas of topics other teams own, by subject.
func Readers(root string) (map[string]LocalVersion, error) {
	out := map[string]LocalVersion{}
	entries, err := os.ReadDir(filepath.Join(root, ReadersDir))
	if os.IsNotExist(err) {
		return out, nil
	}
	if err != nil {
		return nil, err
	}
	for _, e := range entries {
		name := e.Name()
		if e.IsDir() || !strings.HasSuffix(name, ".reader.avsc") {
			continue
		}
		subject := strings.TrimSuffix(name, ".reader.avsc")
		rel := filepath.Join(ReadersDir, name)
		text, err := os.ReadFile(filepath.Join(root, rel))
		if err != nil {
			return nil, err
		}
		out[subject] = LocalVersion{Subject: subject, Path: rel, Text: string(text)}
	}
	return out, nil
}

// LockEntry is one line of the lock.
type LockEntry struct {
	Subject     string
	Version     string // "1", "2", ... or "reader"
	Fingerprint string
}

// ReadLock reads schemas/registry.lock.
func ReadLock(root string) ([]LockEntry, error) {
	f, err := os.Open(filepath.Join(root, LockPath))
	if err != nil {
		return nil, err
	}
	defer f.Close()
	var out []LockEntry
	sc := bufio.NewScanner(f)
	for n := 1; sc.Scan(); n++ {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		fields := strings.Fields(line)
		if len(fields) != 3 {
			return nil, fmt.Errorf("%s:%d: want <subject> <version> <fingerprint>", LockPath, n)
		}
		out = append(out, LockEntry{fields[0], fields[1], fields[2]})
	}
	return out, sc.Err()
}

// ComputeLock returns the lock the repository's schema files call for.
func ComputeLock(root string) ([]LockEntry, error) {
	subjects, err := LocalSubjects(root)
	if err != nil {
		return nil, err
	}
	readers, err := Readers(root)
	if err != nil {
		return nil, err
	}
	var out []LockEntry
	for subject, versions := range subjects {
		for _, v := range versions {
			fp, err := Fingerprint(v.Text)
			if err != nil {
				return nil, fmt.Errorf("%s: %w", v.Path, err)
			}
			out = append(out, LockEntry{subject, strconv.Itoa(v.Version), fp})
		}
	}
	for subject, r := range readers {
		fp, err := Fingerprint(r.Text)
		if err != nil {
			return nil, fmt.Errorf("%s: %w", r.Path, err)
		}
		out = append(out, LockEntry{subject, "reader", fp})
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Subject != out[j].Subject {
			return out[i].Subject < out[j].Subject
		}
		return lockOrder(out[i].Version) < lockOrder(out[j].Version)
	})
	return out, nil
}

func lockOrder(v string) int {
	if n, err := strconv.Atoi(v); err == nil {
		return n
	}
	return 1 << 30
}

// WriteLock writes schemas/registry.lock.
func WriteLock(root string, entries []LockEntry) error {
	var b strings.Builder
	b.WriteString("# Subject, version and fingerprint of every schema file in schemas/ (ADR 0001).\n")
	b.WriteString("# Written by `streamctl gen`. Do not edit by hand.\n")
	for _, e := range entries {
		fmt.Fprintf(&b, "%s %s %s\n", e.Subject, e.Version, e.Fingerprint)
	}
	return os.WriteFile(filepath.Join(root, LockPath), []byte(b.String()), 0o644)
}

// CheckSchemas compares the repository's owned subjects with the registry. A version the
// registry lacks is registered when register is true (deploy's schemas component), in version
// order, so the registry checks each against the one before under the subject's level. Any
// version whose registered schema differs from the file is an error.
func CheckSchemas(ctx context.Context, c *Client, root string, register bool, out io.Writer) error {
	subjects, err := LocalSubjects(root)
	if err != nil {
		return err
	}
	names := make([]string, 0, len(subjects))
	for s := range subjects {
		names = append(names, s)
	}
	sort.Strings(names)
	for _, name := range names {
		subject := topics.Subject(name)
		if subject != name {
			// A namespace (sandbox) registers under its own subject, at production's level.
			if live, err := c.Versions(ctx, subject); (err != nil && IsNotFound(err)) || (err == nil && len(live) == 0) {
				if level, err := c.Compatibility(ctx, name); err == nil && level != "" {
					if err := c.SetCompatibility(ctx, subject, level); err != nil {
						return fmt.Errorf("check-schemas: %s: %w", subject, err)
					}
				}
			}
		}
		live, err := c.Versions(ctx, subject)
		if err != nil && !IsNotFound(err) {
			return fmt.Errorf("check-schemas: %s: %w", subject, err)
		}
		have := map[int]bool{}
		for _, v := range live {
			have[v] = true
		}
		level, _ := c.Compatibility(ctx, subject)
		for _, v := range subjects[name] {
			if have[v.Version] {
				reg, err := c.Version(ctx, subject, v.Version)
				if err != nil {
					return fmt.Errorf("check-schemas: %s v%d: %w", subject, v.Version, err)
				}
				want, err := Fingerprint(v.Text)
				if err != nil {
					return fmt.Errorf("check-schemas: %s: %w", v.Path, err)
				}
				got, err := Fingerprint(reg.Schema)
				if err != nil {
					return fmt.Errorf("check-schemas: %s v%d in the registry: %w", subject, v.Version, err)
				}
				if want != got {
					return fmt.Errorf("check-schemas: %s: v%d differs from the registered version %d (id %d)", subject, v.Version, reg.Version, reg.ID)
				}
				fmt.Fprintf(out, "check-schemas: %s v%d registered (id %d)\n", subject, v.Version, reg.ID)
				continue
			}
			if !register {
				return fmt.Errorf("check-schemas: %s: v%d is not registered", subject, v.Version)
			}
			id, err := c.Register(ctx, subject, v.Text)
			if err != nil {
				if IsIncompatible(err) {
					se := err.(*StatusError)
					if level == "" {
						level = "the subject's"
					}
					return fmt.Errorf("check-schemas: %s: v%d is not %s-compatible with v%d: %s", subject, v.Version, level, v.Version-1, se.Message)
				}
				return fmt.Errorf("check-schemas: %s: registering v%d: %w", subject, v.Version, err)
			}
			reg, err := c.Lookup(ctx, subject, v.Text)
			if err == nil && reg.Version != v.Version {
				return fmt.Errorf("check-schemas: %s: v%d was registered as version %d (id %d): the registry and schemas/ disagree on the history", subject, v.Version, reg.Version, id)
			}
			fmt.Fprintf(out, "check-schemas: %s v%d registered now (id %d)\n", subject, v.Version, id)
		}
		if len(live) > len(subjects[name]) {
			return fmt.Errorf("check-schemas: %s: the registry has %d versions, schemas/ has %d", subject, len(live), len(subjects[name]))
		}
	}
	return nil
}

// CheckReaders resolves each reader schema against every registered version of its subject, as
// a consumer of that topic will meet them (ADR 0001, readers of other teams' topics).
func CheckReaders(ctx context.Context, c *Client, root string, out io.Writer) error {
	readers, err := Readers(root)
	if err != nil {
		return err
	}
	var failed []string
	names := make([]string, 0, len(readers))
	for s := range readers {
		names = append(names, s)
	}
	sort.Strings(names)
	for _, subject := range names {
		r := readers[subject]
		reader, err := avro.ParseWithCache(r.Text, "", &avro.SchemaCache{})
		if err != nil {
			return fmt.Errorf("check-schemas --reader: %s: %w", r.Path, err)
		}
		versions, err := c.Versions(ctx, subject)
		if err != nil {
			return fmt.Errorf("check-schemas --reader: %s: %w", subject, err)
		}
		for _, v := range versions {
			sv, err := c.Version(ctx, subject, v)
			if err != nil {
				return err
			}
			writer, err := avro.ParseWithCache(sv.Schema, "", &avro.SchemaCache{})
			if err != nil {
				return fmt.Errorf("check-schemas --reader: %s v%d (id %d): %w", subject, v, sv.ID, err)
			}
			if _, err := avro.NewSchemaCompatibility().Resolve(reader, writer); err != nil {
				fmt.Fprintf(out, "check-schemas --reader: %s v%d (id %d): FAIL %v\n", subject, v, sv.ID, err)
				failed = append(failed, fmt.Sprintf("%s v%d", subject, v))
				continue
			}
			fmt.Fprintf(out, "check-schemas --reader: %s v%d (id %d): ok\n", subject, v, sv.ID)
		}
	}
	if len(failed) > 0 {
		return fmt.Errorf("check-schemas --reader: %d writer version(s) cannot be read: %s", len(failed), strings.Join(failed, ", "))
	}
	return nil
}
