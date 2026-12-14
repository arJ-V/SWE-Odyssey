// Package topics names topics, consumer groups and subjects (ADR 0006).
//
// Every process and tool resolves names through this package, never with literal strings, so a
// sandbox or a test namespace (SY_NAMESPACE=sbx1, for example) runs the same code against its own
// copies: topic orders.v2 becomes sbx1.orders.v2, group orders-sink becomes sbx1.orders-sink and
// the dead-letter topic of that group sbx1.dlq.orders-sink. The gate rule C2-names enforces this.
//
// The catalog of topics is topics/topics.yaml (Load); deploy's topics component applies it.
package topics

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"gopkg.in/yaml.v3"
)

// DLQPrefix starts the name of every dead-letter topic (ADR 0003).
const DLQPrefix = "dlq."

// Namespace is the current namespace ("" in the deployed environment).
func Namespace() string {
	return strings.Trim(os.Getenv("SY_NAMESPACE"), ". ")
}

func prefix() string {
	if ns := Namespace(); ns != "" {
		return ns + "."
	}
	return ""
}

// Topic returns the name of a topic in the current namespace.
func Topic(name string) string { return prefix() + name }

// Group returns the name of a consumer group in the current namespace.
func Group(name string) string { return prefix() + name }

// DLQ returns the dead-letter topic of a consumer group (given without namespace).
func DLQ(group string) string { return prefix() + DLQPrefix + group }

// Subject returns the registry subject our tools register a contract under in this namespace.
// Schema ids are global, so readers never need it; only registration does (ADR 0006).
func Subject(name string) string { return prefix() + name }

// Strip removes the current namespace from a topic or group name.
func Strip(name string) string { return strings.TrimPrefix(name, prefix()) }

// IsDLQ reports whether a topic (in the current namespace) is a dead-letter topic.
func IsDLQ(topic string) bool { return strings.HasPrefix(Strip(topic), DLQPrefix) }

// GroupOfDLQ returns the group a dead-letter topic belongs to.
func GroupOfDLQ(topic string) string { return strings.TrimPrefix(Strip(topic), DLQPrefix) }

// Spec is one topic of topics/topics.yaml.
type Spec struct {
	Name         string            `yaml:"name"`
	Partitions   int32             `yaml:"partitions"`
	Key          string            `yaml:"key,omitempty"`
	ValueSubject string            `yaml:"value_subject,omitempty"`
	Format       string            `yaml:"format,omitempty"` // avro (default) or json
	Managed      *bool             `yaml:"managed,omitempty"`
	Owner        string            `yaml:"owner,omitempty"`
	Configs      map[string]string `yaml:"configs,omitempty"`
	Doc          string            `yaml:"doc,omitempty"`
}

// IsManaged reports whether deploy creates and maintains the topic (ADR 0008).
func (s Spec) IsManaged() bool { return s.Managed == nil || *s.Managed }

// Retired is a topic that was removed; nothing may refer to it any more (convention C7).
type Retired struct {
	Name    string `yaml:"name"`
	Retired string `yaml:"retired"`
	Note    string `yaml:"note,omitempty"`
}

// Catalog is topics/topics.yaml.
type Catalog struct {
	Defaults map[string]string `yaml:"defaults,omitempty"`
	Topics   []Spec            `yaml:"topics"`
	Retired  []Retired         `yaml:"retired,omitempty"`
}

// Path is where the catalog lives in the repository.
const Path = "topics/topics.yaml"

// Load reads the catalog of the repository at root.
func Load(root string) (*Catalog, error) {
	data, err := os.ReadFile(filepath.Join(root, Path))
	if err != nil {
		return nil, err
	}
	var c Catalog
	if err := yaml.Unmarshal(data, &c); err != nil {
		return nil, fmt.Errorf("%s: %w", Path, err)
	}
	seen := map[string]bool{}
	for i, t := range c.Topics {
		if t.Name == "" || t.Partitions <= 0 {
			return nil, fmt.Errorf("%s: topic %d needs a name and partitions", Path, i+1)
		}
		if seen[t.Name] {
			return nil, fmt.Errorf("%s: topic %s declared twice", Path, t.Name)
		}
		seen[t.Name] = true
		if !t.IsManaged() && t.Owner == "" {
			return nil, fmt.Errorf("%s: topic %s is managed: false but names no owner", Path, t.Name)
		}
	}
	for _, r := range c.Retired {
		if seen[r.Name] {
			return nil, fmt.Errorf("%s: %s is both declared and retired", Path, r.Name)
		}
	}
	return &c, nil
}

// Lookup returns the spec of a topic.
func (c *Catalog) Lookup(name string) (Spec, bool) {
	for _, t := range c.Topics {
		if t.Name == name {
			return t, true
		}
	}
	return Spec{}, false
}

// IsRetired reports whether a topic name is on the retired list.
func (c *Catalog) IsRetired(name string) bool {
	for _, r := range c.Retired {
		if r.Name == name {
			return true
		}
	}
	return false
}

// EffectiveConfigs is a topic's configs on top of the catalog's defaults.
func (c *Catalog) EffectiveConfigs(t Spec) map[string]string {
	out := map[string]string{}
	for k, v := range c.Defaults {
		out[k] = v
	}
	for k, v := range t.Configs {
		out[k] = v
	}
	return out
}

// Names returns every declared topic name, sorted.
func (c *Catalog) Names() []string {
	out := make([]string, 0, len(c.Topics))
	for _, t := range c.Topics {
		out = append(out, t.Name)
	}
	sort.Strings(out)
	return out
}
