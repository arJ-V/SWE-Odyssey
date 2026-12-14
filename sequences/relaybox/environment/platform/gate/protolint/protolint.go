// Package protolint reads the API's protos (api/relay/v1) with protoc and checks that they evolve
// additively against api/proto.lock (ADR 0005): a field or enum value that leaves a message must
// have its number and its name reserved, and no message, service or rpc may disappear or change
// type. `relayctl proto-lint` and the gate (H2-proto-compat, H2-rpc-registry, H2-idem-secret) use
// it; graders run a copy frozen at the base against the start tree's lock.
package protolint

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"

	"google.golang.org/protobuf/encoding/protowire"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/descriptorpb"
)

// secretOption is the number of the (relay.v1.secret) field option (api/relay/v1/common.proto).
const secretOption = 50001

// Field is one message field.
type Field struct {
	Name   string
	Type   string // scalar type, or the full name of a message or enum
	Label  string // optional or repeated
	Secret bool   // marked (relay.v1.secret)
}

// Message is one message.
type Message struct {
	File            string // relay/v1/events.proto
	Fields          map[int32]Field
	ReservedNumbers []int32
	ReservedNames   []string
}

// Enum is one enum.
type Enum struct {
	File            string
	Values          map[int32]string
	ReservedNumbers []int32
	ReservedNames   []string
}

// Method is one rpc.
type Method struct{ Input, Output string }

// Service is one service.
type Service struct {
	File    string
	Methods map[string]Method
}

// API is every message, enum and service of api/relay/v1, by full name (relay.v1.Event).
type API struct {
	Messages map[string]*Message
	Enums    map[string]*Enum
	Services map[string]*Service
}

// Load compiles api/relay/v1/*.proto of the tree at root with protoc.
func Load(root string) (*API, error) {
	protos, err := filepath.Glob(filepath.Join(root, "api", "relay", "v1", "*.proto"))
	if err != nil || len(protos) == 0 {
		return nil, fmt.Errorf("no protos in %s/api/relay/v1", root)
	}
	sort.Strings(protos)
	tmp, err := os.CreateTemp("", "relay-descriptors-*.pb")
	if err != nil {
		return nil, err
	}
	tmp.Close()
	defer os.Remove(tmp.Name())
	args := append([]string{"-I", filepath.Join(root, "api"), "-I", "/usr/include", "--include_imports",
		"--descriptor_set_out=" + tmp.Name()}, protos...)
	if out, err := exec.Command("protoc", args...).CombinedOutput(); err != nil {
		return nil, fmt.Errorf("protoc: %s", strings.TrimSpace(string(out)))
	}
	raw, err := os.ReadFile(tmp.Name())
	if err != nil {
		return nil, err
	}
	var set descriptorpb.FileDescriptorSet
	if err := proto.Unmarshal(raw, &set); err != nil {
		return nil, err
	}
	api := &API{Messages: map[string]*Message{}, Enums: map[string]*Enum{}, Services: map[string]*Service{}}
	for _, f := range set.GetFile() {
		if !strings.HasPrefix(f.GetName(), "relay/") {
			continue
		}
		prefix := f.GetPackage()
		for _, m := range f.GetMessageType() {
			api.addMessage(f.GetName(), prefix, m)
		}
		for _, e := range f.GetEnumType() {
			api.addEnum(f.GetName(), prefix, e)
		}
		for _, s := range f.GetService() {
			svc := &Service{File: f.GetName(), Methods: map[string]Method{}}
			for _, m := range s.GetMethod() {
				svc.Methods[m.GetName()] = Method{Input: strings.TrimPrefix(m.GetInputType(), "."),
					Output: strings.TrimPrefix(m.GetOutputType(), ".")}
			}
			api.Services[prefix+"."+s.GetName()] = svc
		}
	}
	return api, nil
}

func (api *API) addMessage(file, prefix string, m *descriptorpb.DescriptorProto) {
	name := prefix + "." + m.GetName()
	msg := &Message{File: file, Fields: map[int32]Field{}, ReservedNames: m.GetReservedName()}
	for _, f := range m.GetField() {
		typ := strings.ToLower(strings.TrimPrefix(f.GetType().String(), "TYPE_"))
		if f.GetTypeName() != "" {
			typ = strings.TrimPrefix(f.GetTypeName(), ".")
		}
		label := "optional"
		if f.GetLabel() == descriptorpb.FieldDescriptorProto_LABEL_REPEATED {
			label = "repeated"
		}
		msg.Fields[f.GetNumber()] = Field{Name: f.GetName(), Type: typ, Label: label, Secret: secret(f.GetOptions())}
	}
	for _, r := range m.GetReservedRange() {
		for n := r.GetStart(); n < r.GetEnd(); n++ { // end is exclusive in descriptors
			msg.ReservedNumbers = append(msg.ReservedNumbers, n)
		}
	}
	api.Messages[name] = msg
	for _, nested := range m.GetNestedType() {
		api.addMessage(file, name, nested)
	}
	for _, e := range m.GetEnumType() {
		api.addEnum(file, name, e)
	}
}

func (api *API) addEnum(file, prefix string, e *descriptorpb.EnumDescriptorProto) {
	enum := &Enum{File: file, Values: map[int32]string{}, ReservedNames: e.GetReservedName()}
	for _, v := range e.GetValue() {
		enum.Values[v.GetNumber()] = v.GetName()
	}
	for _, r := range e.GetReservedRange() {
		for n := r.GetStart(); n <= r.GetEnd(); n++ { // end is inclusive for enums
			enum.ReservedNumbers = append(enum.ReservedNumbers, n)
		}
	}
	api.Enums[prefix+"."+e.GetName()] = enum
}

// secret reads the (relay.v1.secret) option from a field's options, from their wire form (the
// option is a known extension when the generated code is linked in, an unknown field otherwise).
func secret(opts *descriptorpb.FieldOptions) bool {
	if opts == nil {
		return false
	}
	b, err := proto.Marshal(opts)
	if err != nil {
		return false
	}
	for len(b) > 0 {
		num, typ, n := protowire.ConsumeTag(b)
		if n < 0 {
			return false
		}
		b = b[n:]
		if num == secretOption && typ == protowire.VarintType {
			v, m := protowire.ConsumeVarint(b)
			return m > 0 && v != 0
		}
		m := protowire.ConsumeFieldValue(num, typ, b)
		if m < 0 {
			return false
		}
		b = b[m:]
	}
	return false
}

// HasSecret reports whether a message holds a secret field, directly or in a message it holds.
func (api *API) HasSecret(message string) bool {
	return api.hasSecret(message, map[string]bool{})
}

func (api *API) hasSecret(message string, seen map[string]bool) bool {
	if seen[message] {
		return false
	}
	seen[message] = true
	m, ok := api.Messages[message]
	if !ok {
		return false
	}
	for _, f := range m.Fields {
		if f.Secret || api.hasSecret(f.Type, seen) {
			return true
		}
	}
	return false
}

// ShortName is a full name without the package: relay.v1.Event -> Event.
func ShortName(full string) string {
	return strings.TrimPrefix(full, "relay.v1.")
}
