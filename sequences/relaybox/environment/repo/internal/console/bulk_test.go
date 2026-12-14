package console

import (
	"bytes"
	"strings"
	"testing"
)

func TestQuotaCSVRoundTrip(t *testing.T) {
	quotas := []Quota{
		{TenantID: "t-a", Plan: "pro", HasQuota: true, Weight: 5, MaxInFlight: 500, Note: "contract C-12, weight 5"},
		{TenantID: "t-b", Plan: "basic"},
	}
	var b bytes.Buffer
	if err := WriteQuotaCSV(&b, quotas, map[string]int{"pro": 2, "basic": 1}); err != nil {
		t.Fatal(err)
	}
	rows, err := ReadQuotaCSV(&b)
	if err != nil {
		t.Fatal(err)
	}
	if len(rows) != 2 || rows[0].Weight != 5 || rows[0].Note != "contract C-12, weight 5" || rows[1].Weight != 1 || rows[1].MaxInFlight != 500 {
		t.Fatalf("rows %+v", rows)
	}
}

func TestReadQuotaCSVRefusesBadFiles(t *testing.T) {
	cases := map[string]string{
		"header":   "tenant,weight\nt-a,1\n",
		"twice":    "tenant,plan,weight,max_in_flight,note\nt-a,pro,2,500,\nt-a,pro,3,500,x\n",
		"weight":   "tenant,plan,weight,max_in_flight,note\nt-a,pro,0,500,\n",
		"max":      "tenant,plan,weight,max_in_flight,note\nt-a,pro,2,many,\n",
		"columns":  "tenant,plan,weight,max_in_flight,note\nt-a,pro,2\n",
		"noTenant": "tenant,plan,weight,max_in_flight,note\n,pro,2,500,\n",
	}
	for name, text := range cases {
		if _, err := ReadQuotaCSV(strings.NewReader(text)); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

func TestDiffQuotas(t *testing.T) {
	quotas := []Quota{
		{TenantID: "t-a", Plan: "pro", HasQuota: true, Weight: 2, MaxInFlight: 500},
		{TenantID: "t-b", Plan: "basic"},
		{TenantID: "t-c", Plan: "basic", HasQuota: true, Weight: 1, MaxInFlight: 500},
	}
	plans := map[string]int{"pro": 2, "basic": 1}
	rows := []QuotaRow{
		{Line: 2, Tenant: "t-a", Plan: "pro", Weight: 6, MaxInFlight: 500, Note: "contract C-40"},
		{Line: 3, Tenant: "t-b", Plan: "basic", Weight: 1, MaxInFlight: 500},
		{Line: 4, Tenant: "t-c", Plan: "basic", Weight: 1, MaxInFlight: 500},
	}
	changes, err := DiffQuotas(rows, quotas, plans)
	if err != nil {
		t.Fatal(err)
	}
	if len(changes) != 2 || changes[0].Row.Tenant != "t-a" || !changes[0].Weight || !changes[0].Note || changes[1].Row.Tenant != "t-b" || !changes[1].Create {
		t.Fatalf("changes %+v", changes)
	}
	if !strings.Contains(changes[0].String(), "weight 2 -> 6") || !strings.Contains(changes[1].String(), "create") {
		t.Fatalf("plan lines %q %q", changes[0], changes[1])
	}
	for name, bad := range map[string][]QuotaRow{
		"unexplained weight": {{Line: 2, Tenant: "t-a", Plan: "pro", Weight: 6, MaxInFlight: 500}},
		"wrong plan":         {{Line: 2, Tenant: "t-a", Plan: "basic", Weight: 1, MaxInFlight: 500}},
		"unknown tenant":     {{Line: 2, Tenant: "t-z", Weight: 1, MaxInFlight: 500}},
	} {
		if _, err := DiffQuotas(bad, quotas, plans); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}
