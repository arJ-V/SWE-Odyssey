package kafkax_test

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kfake"
	"github.com/twmb/franz-go/pkg/kgo"
	"github.com/twmb/franz-go/pkg/kmsg"

	"streamyard/pkg/kafkax"
	"streamyard/pkg/topics"
)

const repoRoot = "../.."

func needStrings(ns []kafkax.Need) []string {
	var out []string
	for _, n := range ns {
		out = append(out, n.String())
	}
	return out
}

func TestServiceNeedsFollowsTheServiceDeclaration(t *testing.T) {
	t.Setenv("SY_NAMESPACE", "")
	svc := topics.ServiceSpec{Name: "sy-prices", Group: "prices-sink", Topics: []string{"prices.v1"}, DLQ: true}
	got := strings.Join(needStrings(kafkax.ServiceNeeds(svc, nil)), "\n")
	want := "READ on topic prices.v1 (sy-prices consumes it)\n" +
		"READ on group prices-sink (sy-prices's consumer group)\n" +
		"WRITE on topic dlq.prices-sink (sy-prices dead-letters to it)"
	if got != want {
		t.Errorf("needs:\n%s\nwant:\n%s", got, want)
	}
	indexer := topics.ServiceSpec{Name: "sy-index", Group: "index", TopicsFrom: "deploy/dlq.yaml"}
	got = strings.Join(needStrings(kafkax.ServiceNeeds(indexer, []string{"a-sink", "b-sink"})), "\n")
	if !strings.Contains(got, "READ on topic dlq.a-sink") || !strings.Contains(got, "READ on topic dlq.b-sink") || strings.Contains(got, "WRITE") {
		t.Errorf("an indexer's needs:\n%s", got)
	}
	if n := kafkax.ServiceNeeds(topics.ServiceSpec{Name: "sy-web"}, nil); n != nil {
		t.Errorf("a service without a group needs %v", n)
	}
	t.Setenv("SY_NAMESPACE", "sbx3")
	for _, n := range kafkax.ServiceNeeds(svc, nil) {
		if !strings.HasPrefix(n.Name, topics.Namespace()+".") {
			t.Errorf("in a sandbox, %s is not namespaced", n)
		}
	}
}

func grant(principal string, res kmsg.ACLResourceType, name string, pat kadm.ACLPattern, op kadm.ACLOperation, allow bool) kafkax.Grant {
	return kafkax.Grant{Principal: principal, Host: "*", Resource: res, Name: name, Pattern: pat, Op: op, Allow: allow}
}

func TestAllowedFollowsTheAuthorizersRules(t *testing.T) {
	const me = "User:svc-prices"
	topic, group := kmsg.ACLResourceTypeTopic, kmsg.ACLResourceTypeGroup
	lit, pre := kadm.ACLPatternLiteral, kadm.ACLPatternPrefixed
	read := kafkax.Need{Resource: topic, Name: "prices.v1", Op: kadm.OpRead, Why: "t"}
	describe := kafkax.Need{Resource: topic, Name: "prices.v1", Op: kadm.OpDescribe, Why: "t"}
	write := kafkax.Need{Resource: topic, Name: "dlq.prices-sink", Op: kadm.OpWrite, Why: "t"}
	cases := []struct {
		name   string
		grants []kafkax.Grant
		need   kafkax.Need
		ok     bool
		why    string
	}{
		{"exact", []kafkax.Grant{grant(me, topic, "prices.v1", lit, kadm.OpRead, true)}, read, true, "allowed by ALLOW"},
		{"nothing", nil, read, false, "no ACL grants it"},
		{"other user", []kafkax.Grant{grant("User:other", topic, "prices.v1", lit, kadm.OpRead, true)}, read, false, "no ACL"},
		{"every user", []kafkax.Grant{grant("User:*", topic, "prices.v1", lit, kadm.OpRead, true)}, read, true, ""},
		{"wildcard name", []kafkax.Grant{grant(me, topic, "*", lit, kadm.OpRead, true)}, read, true, ""},
		{"prefixed", []kafkax.Grant{grant(me, topic, "dlq.", pre, kadm.OpWrite, true)}, write, true, ""},
		{"prefix is not literal", []kafkax.Grant{grant(me, topic, "dlq.", lit, kadm.OpWrite, true)}, write, false, ""},
		{"ALL", []kafkax.Grant{grant(me, topic, "prices.v1", lit, kadm.OpAll, true)}, kafkax.Need{Resource: topic, Name: "prices.v1", Op: kadm.OpWrite, Why: "t"}, true, ""},
		{"READ implies DESCRIBE", []kafkax.Grant{grant(me, topic, "prices.v1", lit, kadm.OpRead, true)}, describe, true, ""},
		{"DESCRIBE does not imply READ", []kafkax.Grant{grant(me, topic, "prices.v1", lit, kadm.OpDescribe, true)}, read, false, ""},
		{"READ is not WRITE", []kafkax.Grant{grant(me, topic, "dlq.prices-sink", lit, kadm.OpRead, true)}, write, false, ""},
		{"a group grant is not a topic grant", []kafkax.Grant{grant(me, group, "prices.v1", lit, kadm.OpRead, true)}, read, false, ""},
		{"deny wins", []kafkax.Grant{
			grant(me, topic, "*", lit, kadm.OpAll, true),
			grant("User:*", topic, "dlq.", pre, kadm.OpWrite, false),
		}, write, false, "denied by DENY User:* WRITE on topic dlq. (prefixed)"},
		{"a deny elsewhere does not matter", []kafkax.Grant{
			grant(me, topic, "prices.v1", lit, kadm.OpRead, true),
			grant(me, topic, "prices.v1", lit, kadm.OpWrite, false),
		}, read, true, ""},
	}
	for _, c := range cases {
		ok, why := kafkax.Allowed(c.grants, me, c.need)
		if ok != c.ok || !strings.Contains(why, c.why) {
			t.Errorf("%s: Allowed = %v (%s), want %v (%s)", c.name, ok, why, c.ok, c.why)
		}
	}
	hostOnly := grant(me, topic, "prices.v1", lit, kadm.OpRead, true)
	hostOnly.Host = "10.0.0.7"
	if ok, _ := kafkax.Allowed([]kafkax.Grant{hostOnly}, me, read); ok {
		t.Error("a grant for one host counts as a grant from anywhere")
	}
}

// A cluster with an authorizer (kfake with SASL and ACLs): the platform's admin seeds the
// service's user with READ on its topic and group and a prefixed DENY of WRITE on dead-letter
// topics. CheckService, run as the admin through kafkax's own SCRAM options, reports the
// dead-letter topic; the service's own produce to it is refused, as the check said.
func TestCheckServiceReadsTheClustersACLs(t *testing.T) {
	const mech = "SCRAM-SHA-256"
	c, err := kfake.NewCluster(kfake.NumBrokers(1), kfake.EnableSASL(), kfake.EnableACLs(),
		kfake.Superuser(mech, "platform-admin", "admin-pw"),
		kfake.User(mech, "svc-prices", "svc-pw",
			kfake.ACL{Resource: kmsg.ACLResourceTypeTopic, Name: "prices.v1", Operation: kmsg.ACLOperationRead, Allow: true},
			kfake.ACL{Resource: kmsg.ACLResourceTypeGroup, Name: "prices-sink", Operation: kmsg.ACLOperationRead, Allow: true},
			kfake.ACL{Resource: kmsg.ACLResourceTypeTopic, Name: "dlq.", Pattern: kmsg.ACLResourcePatternTypePrefixed,
				Operation: kmsg.ACLOperationWrite, Allow: false},
		))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(c.Close)
	t.Setenv("SY_NAMESPACE", "")
	admin := kafkax.Identity{Brokers: c.ListenAddrs(), User: "platform-admin", Password: "admin-pw", Mechanism: mech}
	cl, err := kgo.NewClient(admin.Options()...)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(cl.Close)
	adm := kadm.NewClient(cl)
	ctx := context.Background()
	for _, name := range []string{"prices.v1", "dlq.prices-sink"} {
		if _, err := adm.CreateTopic(ctx, 1, 1, nil, name); err != nil {
			t.Fatal(err)
		}
	}
	grants, err := kafkax.DescribeGrants(ctx, adm, "User:svc-prices")
	if err != nil {
		t.Fatal(err)
	}
	if len(grants) != 3 {
		t.Fatalf("grants %v, want the two allows and the deny", grants)
	}
	svc := topics.ServiceSpec{Name: "sy-prices", Group: "prices-sink", Topics: []string{"prices.v1"}, DLQ: true}
	missing, err := kafkax.CheckService(ctx, adm, "svc-prices", svc, nil)
	if err != nil {
		t.Fatal(err)
	}
	if len(missing) != 1 || !strings.Contains(missing[0], "denied by DENY User:svc-prices WRITE on topic dlq. (prefixed)") {
		t.Fatalf("missing %q", missing)
	}

	self := kafkax.Identity{Brokers: c.ListenAddrs(), User: "svc-prices", Password: "svc-pw", Mechanism: mech}
	pcl, err := kgo.NewClient(append(self.Options(), kgo.RecordRetries(1))...)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pcl.Close)
	pctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	err = pcl.ProduceSync(pctx, &kgo.Record{Topic: "dlq.prices-sink", Value: []byte("letter")}).FirstErr()
	if err == nil {
		t.Error("the service could produce to the topic CheckService says it lacks WRITE on")
	}
}
