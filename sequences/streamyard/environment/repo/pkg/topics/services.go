package topics

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"

	"gopkg.in/yaml.v3"
)

// ServicesPath is the process list (ADR 0006): every service, its consumer group and topics.
const ServicesPath = "deploy/services.yaml"

// ServiceSpec is one service of deploy/services.yaml.
type ServiceSpec struct {
	Name   string   `yaml:"name"`
	Cmd    string   `yaml:"cmd"`
	Group  string   `yaml:"group,omitempty"`
	Topics []string `yaml:"topics,omitempty"`
	DLQ    bool     `yaml:"dlq,omitempty"`
	// TopicsFrom names a file the service's topics come from instead (sy-audit reads every
	// topic of deploy/dlq.yaml).
	TopicsFrom string            `yaml:"topics_from,omitempty"`
	Replicas   int               `yaml:"replicas,omitempty"`
	Env        map[string]string `yaml:"env,omitempty"`
	Doc        string            `yaml:"doc,omitempty"`
}

// Services is deploy/services.yaml.
type Services struct {
	Services []ServiceSpec `yaml:"services"`
}

// Root is the repository a process runs from: SY_REPO, or the working directory.
func Root() string {
	if r := os.Getenv("SY_REPO"); r != "" {
		return r
	}
	return "."
}

// LoadServices reads deploy/services.yaml of the repository at root.
func LoadServices(root string) (*Services, error) {
	data, err := os.ReadFile(filepath.Join(root, ServicesPath))
	if err != nil {
		return nil, err
	}
	var s Services
	if err := yaml.Unmarshal(data, &s); err != nil {
		return nil, fmt.Errorf("%s: %w", ServicesPath, err)
	}
	seen := map[string]bool{}
	groups := map[string]string{}
	for i, svc := range s.Services {
		if svc.Name == "" || svc.Cmd == "" {
			return nil, fmt.Errorf("%s: service %d needs a name and a cmd", ServicesPath, i+1)
		}
		if seen[svc.Name] {
			return nil, fmt.Errorf("%s: service %s declared twice", ServicesPath, svc.Name)
		}
		seen[svc.Name] = true
		if svc.Group != "" {
			if other, ok := groups[svc.Group]; ok {
				return nil, fmt.Errorf("%s: group %s is used by %s and %s", ServicesPath, svc.Group, other, svc.Name)
			}
			groups[svc.Group] = svc.Name
			if len(svc.Topics) == 0 && svc.TopicsFrom == "" {
				return nil, fmt.Errorf("%s: service %s has a group but no topics", ServicesPath, svc.Name)
			}
		}
		if s.Services[i].Replicas == 0 {
			s.Services[i].Replicas = 1
		}
	}
	return &s, nil
}

// Lookup returns a service by name.
func (s *Services) Lookup(name string) (ServiceSpec, bool) {
	for _, svc := range s.Services {
		if svc.Name == name {
			return svc, true
		}
	}
	return ServiceSpec{}, false
}

// Groups returns every consumer group, sorted.
func (s *Services) Groups() []string {
	var out []string
	for _, svc := range s.Services {
		if svc.Group != "" {
			out = append(out, svc.Group)
		}
	}
	sort.Strings(out)
	return out
}

// Service returns this process's entry in deploy/services.yaml.
func Service(name string) (ServiceSpec, error) {
	s, err := LoadServices(Root())
	if err != nil {
		return ServiceSpec{}, err
	}
	svc, ok := s.Lookup(name)
	if !ok {
		return ServiceSpec{}, fmt.Errorf("%s: no service %s", ServicesPath, name)
	}
	return svc, nil
}
