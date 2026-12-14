package kafkax

// ACL checks (ADR 0014). The platform, not this team, creates users and ACLs, so a new consumer or
// a new dead-letter topic only works once the platform has granted its identity what it needs.
// ServiceNeeds says what a service of deploy/services.yaml needs; Missing compares that with the
// ACLs the cluster holds (DescribeGrants), with the authorizer's rules:
//
//   - a DENY that matches wins over any ALLOW;
//   - ALL matches every operation; READ, WRITE, DELETE and ALTER imply DESCRIBE, ALTER_CONFIGS
//     implies DESCRIBE_CONFIGS;
//   - the principal User:* and the resource name * (literal) match everyone and everything;
//     a PREFIXED pattern matches names that start with it;
//   - the host * matches every host (we only check *: processes run on hosts we do not choose).
//
// Our identity cannot read ACLs on every cluster (describing them needs DESCRIBE on the cluster);
// DescribeGrants then fails with the broker's authorization error and the caller says so.

import (
	"context"
	"fmt"
	"sort"
	"strings"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kmsg"

	"streamyard/pkg/topics"
)

// Need is one permission a service needs.
type Need struct {
	Resource kmsg.ACLResourceType
	Name     string // the cluster's name (namespaced)
	Op       kadm.ACLOperation
	Why      string
}

func (n Need) String() string {
	return fmt.Sprintf("%s on %s %s (%s)", opName(n.Op), resourceName(n.Resource), n.Name, n.Why)
}

func opName(op kadm.ACLOperation) string {
	return strings.ToUpper(strings.TrimPrefix(op.String(), "ACLOperation"))
}

func resourceName(r kmsg.ACLResourceType) string {
	switch r {
	case kmsg.ACLResourceTypeTopic:
		return "topic"
	case kmsg.ACLResourceTypeGroup:
		return "group"
	case kmsg.ACLResourceTypeCluster:
		return "cluster"
	case kmsg.ACLResourceTypeTransactionalId:
		return "transactional id"
	}
	return strings.ToLower(r.String())
}

// ServiceNeeds lists what a service needs on the cluster: READ on each topic it consumes and on
// its group, and WRITE on its dead-letter topic when it dead-letters. A service whose topics come
// from deploy/dlq.yaml (sy-audit) reads every registered dead-letter topic, given as dlqGroups.
// A service with no group (sy-api) needs nothing of Kafka.
func ServiceNeeds(svc topics.ServiceSpec, dlqGroups []string) []Need {
	var out []Need
	if svc.Group == "" {
		return nil
	}
	for _, t := range svc.Topics {
		out = append(out, Need{kmsg.ACLResourceTypeTopic, topics.Topic(t), kadm.OpRead, svc.Name + " consumes it"})
	}
	if svc.TopicsFrom != "" {
		for _, g := range dlqGroups {
			out = append(out, Need{kmsg.ACLResourceTypeTopic, topics.DLQ(g), kadm.OpRead, svc.Name + " indexes it (" + svc.TopicsFrom + ")"})
		}
	}
	out = append(out, Need{kmsg.ACLResourceTypeGroup, topics.Group(svc.Group), kadm.OpRead, svc.Name + "'s consumer group"})
	if svc.DLQ {
		out = append(out, Need{kmsg.ACLResourceTypeTopic, topics.DLQ(svc.Group), kadm.OpWrite, svc.Name + " dead-letters to it"})
	}
	return out
}

// Grant is one ACL as the cluster holds it.
type Grant struct {
	Principal string // User:<name>, or User:*
	Host      string
	Resource  kmsg.ACLResourceType
	Name      string
	Pattern   kadm.ACLPattern
	Op        kadm.ACLOperation
	Allow     bool
}

func (g Grant) String() string {
	verb := "ALLOW"
	if !g.Allow {
		verb = "DENY"
	}
	pat := "literal"
	if g.Pattern == kadm.ACLPatternPrefixed {
		pat = "prefixed"
	}
	return fmt.Sprintf("%s %s %s on %s %s (%s) from %s", verb, g.Principal, opName(g.Op), resourceName(g.Resource), g.Name, pat, g.Host)
}

// Principal is the ACL principal of a SCRAM user.
func Principal(user string) string {
	if strings.HasPrefix(user, "User:") {
		return user
	}
	return "User:" + user
}

// implies reports whether a granted operation covers a needed one.
func implies(granted, needed kadm.ACLOperation) bool {
	if granted == needed || granted == kadm.OpAll {
		return true
	}
	switch needed {
	case kadm.OpDescribe:
		return granted == kadm.OpRead || granted == kadm.OpWrite || granted == kadm.OpDelete || granted == kadm.OpAlter
	case kadm.OpDescribeConfigs:
		return granted == kadm.OpAlterConfigs
	}
	return false
}

func (g Grant) matches(principal string, n Need) bool {
	if g.Principal != principal && g.Principal != "User:*" {
		return false
	}
	if g.Host != "*" && g.Host != "" {
		return false
	}
	if g.Resource != n.Resource {
		return false
	}
	switch g.Pattern {
	case kadm.ACLPatternPrefixed:
		if !strings.HasPrefix(n.Name, g.Name) {
			return false
		}
	default:
		if g.Name != n.Name && g.Name != "*" {
			return false
		}
	}
	return implies(g.Op, n.Op)
}

// Allowed reports whether the grants let principal do what n needs, and which grant decides it.
func Allowed(grants []Grant, principal string, n Need) (bool, string) {
	var allow *Grant
	for i, g := range grants {
		if !g.matches(principal, n) {
			continue
		}
		if !g.Allow {
			return false, "denied by " + g.String()
		}
		if allow == nil {
			allow = &grants[i]
		}
	}
	if allow == nil {
		return false, "no ACL grants it"
	}
	return true, "allowed by " + allow.String()
}

// Missing returns the needs the grants do not allow, each with why.
func Missing(grants []Grant, principal string, needs []Need) []string {
	var out []string
	for _, n := range needs {
		if ok, why := Allowed(grants, principal, n); !ok {
			out = append(out, n.String()+": "+why)
		}
	}
	return out
}

// DescribeGrants returns every ACL of the cluster that names the principal or User:*.
func DescribeGrants(ctx context.Context, adm *kadm.Client, principal string) ([]Grant, error) {
	b := kadm.NewACLs().AnyResource().
		Allow(principal, "User:*").AllowHosts().
		Deny(principal, "User:*").DenyHosts().
		Operations(kadm.OpAny).
		ResourcePatternType(kadm.ACLPatternAny)
	results, err := adm.DescribeACLs(ctx, b)
	if err != nil {
		return nil, err
	}
	seen := map[Grant]bool{}
	var out []Grant
	for _, r := range results {
		if r.Err != nil {
			return nil, fmt.Errorf("kafkax: describing ACLs: %w", r.Err)
		}
		for _, d := range r.Described {
			g := Grant{Principal: d.Principal, Host: d.Host, Resource: d.Type, Name: d.Name, Pattern: d.Pattern,
				Op: d.Operation, Allow: d.Permission == kmsg.ACLPermissionTypeAllow}
			if !seen[g] {
				seen[g] = true
				out = append(out, g)
			}
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].String() < out[j].String() })
	return out, nil
}

// CheckService returns what a service's identity lacks on the cluster (nothing when all is
// granted).
func CheckService(ctx context.Context, adm *kadm.Client, user string, svc topics.ServiceSpec, dlqGroups []string) ([]string, error) {
	needs := ServiceNeeds(svc, dlqGroups)
	if len(needs) == 0 {
		return nil, nil
	}
	principal := Principal(user)
	grants, err := DescribeGrants(ctx, adm, principal)
	if err != nil {
		return nil, err
	}
	return Missing(grants, principal, needs), nil
}
