package registry_test

import (
	"bytes"
	"strings"
	"testing"

	"streamyard/pkg/registry"
)

// The offline compatibility report of a subject's versions (ADR 0001 rules 3 and 5).

func versions(texts ...string) []registry.LocalVersion {
	var out []registry.LocalVersion
	for i, t := range texts {
		out = append(out, registry.LocalVersion{Subject: "prices.v1-value", Version: i + 1, Text: t})
	}
	return out
}

func price(fields string) string {
	return `{"type":"record","name":"Price","namespace":"sy.prices","fields":[` + fields + `]}`
}

const (
	fSKU      = `{"name":"sku","type":"string"}`
	fAmount   = `{"name":"amount_minor","type":"long"}`
	fAmountI  = `{"name":"amount_minor","type":"int"}`
	fCurrency = `{"name":"currency","type":"string"}`
	fCurDef   = `{"name":"currency","type":"string","default":"EUR"}`
)

func channel(symbols string, def string) string {
	d := ""
	if def != "" {
		d = `,"default":"` + def + `"`
	}
	return `{"name":"channel","type":{"type":"enum","name":"Channel","symbols":[` + symbols + `]` + d + `}}`
}

func findings(fs []registry.HistoryFinding) string {
	var out []string
	for _, f := range fs {
		out = append(out, f.String())
	}
	return strings.Join(out, "\n")
}

func TestAHistoryThatKeepsFULL(t *testing.T) {
	vs := versions(
		price(fSKU+","+fAmount),
		price(fSKU+","+fAmount+","+fCurDef),                                       // a field with a default
		price(fSKU+","+fAmount+","+fCurDef+","+channel(`"STORE","WEB"`, "STORE")), // a new field: an enum with a default... with no field default
	)
	fs := registry.CheckVersions("prices.v1-value", vs, registry.LevelFull)
	// v3's channel field has no field default: v3 cannot read v2's data.
	if got := findings(fs); !strings.Contains(got, "prices.v1-value v2 -> v3: FULL (backward): v3 cannot read v2's data: reader field channel is missing in writer schema and has no default") || len(fs) != 1 {
		t.Errorf("findings:\n%s", got)
	}
	vs[2].Text = price(fSKU + "," + fAmount + "," + fCurDef + `,{"name":"channel","type":{"type":"enum","name":"Channel","symbols":["STORE","WEB"],"default":"STORE"},"default":"STORE"}`)
	if fs := registry.CheckVersions("prices.v1-value", vs, registry.LevelFull); len(fs) != 0 {
		t.Errorf("a history that keeps FULL:\n%s", findings(fs))
	}
}

func TestFieldsAddedOrRemovedWithoutADefault(t *testing.T) {
	added := registry.CheckVersions("prices.v1-value", versions(price(fSKU), price(fSKU+","+fCurrency)), registry.LevelFull)
	if got := findings(added); len(added) != 1 || !strings.Contains(got, "FULL (backward): v2 cannot read v1's data: reader field currency is missing") {
		t.Errorf("added without default:\n%s", got)
	}
	removed := registry.CheckVersions("prices.v1-value", versions(price(fSKU+","+fCurrency), price(fSKU)), registry.LevelFull)
	if got := findings(removed); len(removed) != 1 || !strings.Contains(got, "FULL (forward): v1's readers cannot read v2's data: reader field currency is missing") {
		t.Errorf("removed without default:\n%s", got)
	}
	if fs := registry.CheckVersions("prices.v1-value", versions(price(fSKU+","+fCurrency), price(fSKU)), registry.LevelBackward); len(fs) != 0 {
		t.Errorf("removing a field is BACKWARD compatible:\n%s", findings(fs))
	}
}

func TestATypeOnlyOneSideCanPromote(t *testing.T) {
	fs := registry.CheckVersions("prices.v1-value", versions(price(fSKU+","+fAmountI), price(fSKU+","+fAmount)), registry.LevelFull)
	got := findings(fs)
	if len(fs) != 1 || !strings.Contains(got, "FULL (forward)") || !strings.Contains(got, "reader schema int not compatible with writer schema long") {
		t.Errorf("int to long:\n%s", got)
	}
}

func TestAnEnumGainsASymbolOnlyAfterADefault(t *testing.T) {
	withField := func(symbols, def string) string {
		return price(fSKU + "," + strings.TrimSuffix(channel(symbols, def), "}") + `,"default":"STORE"}`)
	}
	direct := registry.CheckVersions("prices.v1-value", versions(
		withField(`"STORE","WEB"`, ""),
		withField(`"STORE","WEB","MARKETPLACE"`, ""),
	), registry.LevelFull)
	got := findings(direct)
	if !strings.Contains(got, "v1 -> v2: enum-default: enum sy.prices.Channel gains MARKETPLACE, but the version before gives sy.prices.Channel no default") {
		t.Errorf("a symbol added directly:\n%s", got)
	}
	if !strings.Contains(got, "FULL (forward): v1's readers cannot read v2's data: reader sy.prices.Channel is missing symbol MARKETPLACE") {
		t.Errorf("the forward failure's reason:\n%s", got)
	}
	twoSteps := registry.CheckVersions("prices.v1-value", versions(
		withField(`"STORE","WEB"`, ""),
		withField(`"STORE","WEB"`, "STORE"),
		withField(`"STORE","WEB","MARKETPLACE"`, "STORE"),
	), registry.LevelFull)
	if len(twoSteps) != 0 {
		t.Errorf("a default first, then the symbol:\n%s", findings(twoSteps))
	}
}

func TestFullTransitiveChecksEveryEarlierVersion(t *testing.T) {
	vs := versions(
		price(fSKU),
		price(fSKU+","+fCurDef),
		price(fSKU+","+fCurrency), // drops the default: fine against v2, not against v1
	)
	if fs := registry.CheckVersions("prices.v1-value", vs, registry.LevelFull); len(fs) != 0 {
		t.Errorf("FULL (each against the one before):\n%s", findings(fs))
	}
	fs := registry.CheckVersions("prices.v1-value", vs, registry.LevelFullTransitive)
	if got := findings(fs); len(fs) != 1 || !strings.Contains(got, "v1 -> v3: FULL (backward): v3 cannot read v1's data: reader field currency") {
		t.Errorf("FULL_TRANSITIVE:\n%s", got)
	}
}

func TestAVersionThatDoesNotParse(t *testing.T) {
	fs := registry.CheckVersions("prices.v1-value", versions(price(fSKU), `{"type":"record","name":"Price","fields":[{"name":"sku"}]}`, price(fSKU)), registry.LevelFull)
	if got := findings(fs); len(fs) != 1 || !strings.HasPrefix(got, "prices.v1-value v2: parse:") {
		t.Errorf("parse error:\n%s", got)
	}
}

// The repository's own contracts keep their history (every version FULL against the one before,
// enums widened in two steps). This holds at every release.
func TestTheRepositorysContractsKeepTheirHistory(t *testing.T) {
	subjects, fs, err := registry.CheckHistory("../..")
	if err != nil {
		t.Fatal(err)
	}
	if len(subjects) == 0 {
		t.Fatal("no owned subjects in schemas/")
	}
	if len(fs) != 0 {
		var b bytes.Buffer
		_ = registry.WriteHistoryReport(&b, subjects, fs)
		t.Errorf("the repository's contracts break their history:\n%s", b.String())
	}
}
