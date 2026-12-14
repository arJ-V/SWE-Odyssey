// sy-prodgen writes streamyard's production (docs/design/streamyard/SEQUENCE.md 2.3, 6) from one
// seeded history, in an image build stage:
//
//	sy-prodgen --schemas <repo>/schemas --out <dir>
//
// <dir>/redpanda/production.bundle and manifest.json   the Redpanda side (sy-seed applies it)
// <dir>/pg/*.tsv and load.sql                          the Postgres side (loaded after the base migrations)
// <dir>/facts/                                         what graders expect (copied to testing/, never to an image)
//
// Same inputs, same bytes: the generator is seeded and never reads a clock.
package main

import (
	"fmt"
	"math/rand/v2"
	"sort"
	"time"
)

var (
	start    = time.Date(2026, 10, 1, 0, 0, 0, 0, time.UTC)
	snapshot = time.Date(2026, 11, 30, 8, 0, 0, 0, time.UTC)

	london, _    = time.LoadLocation("Europe/London")
	dublin, _    = time.LoadLocation("Europe/Dublin")
	berlin, _    = time.LoadLocation("Europe/Berlin")
	amsterdam, _ = time.LoadLocation("Europe/Amsterdam")
)

// Store is a store of the directory.
type Store struct {
	ID       string
	Name     string
	City     string
	Country  string
	Zone     *time.Location
	ZoneName string
	Currency string
	Opened   string
	Kiosks   bool
	TillRate float64 // till sales per open hour
	Basket   int64   // typical line price, minor units
	North    bool    // UK stores served from MAN1 (else BHX1)
	Fw5      time.Time
}

var storeList = []Store{
	{ID: "201", Name: "London Bridge", City: "London", Kiosks: true},
	{ID: "202", Name: "Islington", City: "London"},
	{ID: "203", Name: "Clapham Junction", City: "London"},
	{ID: "204", Name: "Canary Wharf", City: "London"},
	{ID: "205", Name: "London Holborn", City: "London", Kiosks: true},
	{ID: "206", Name: "Stratford", City: "London"},
	{ID: "207", Name: "Camden Town", City: "London"},
	{ID: "208", Name: "Croydon", City: "London"},
	{ID: "209", Name: "Birmingham New Street", City: "Birmingham"},
	{ID: "210", Name: "Bristol Cabot", City: "Bristol"},
	{ID: "211", Name: "Leeds Briggate", City: "Leeds", North: true},
	{ID: "212", Name: "Glasgow Buchanan", City: "Glasgow", North: true},
	{ID: "213", Name: "Edinburgh Princes St", City: "Edinburgh", North: true},
	{ID: "214", Name: "Manchester Piccadilly", City: "Manchester", Kiosks: true, North: true},
	{ID: "215", Name: "Liverpool One", City: "Liverpool", North: true},
	{ID: "216", Name: "Newcastle Eldon", City: "Newcastle", North: true},
	{ID: "217", Name: "Sheffield Moor", City: "Sheffield", North: true},
	{ID: "218", Name: "Nottingham Victoria", City: "Nottingham"},
	{ID: "219", Name: "Cardiff Queen St", City: "Cardiff"},
	{ID: "220", Name: "Brighton Churchill", City: "Brighton"},
	{ID: "221", Name: "Oxford Westgate", City: "Oxford"},
	{ID: "222", Name: "Cambridge Grand Arcade", City: "Cambridge"},
	{ID: "223", Name: "Reading Oracle", City: "Reading"},
	{ID: "224", Name: "York Coppergate", City: "York", North: true},
	{ID: "251", Name: "Dublin Grafton St", City: "Dublin", Kiosks: true},
	{ID: "252", Name: "Dublin Dundrum", City: "Dublin"},
	{ID: "253", Name: "Dublin Liffey Valley", City: "Dublin"},
	{ID: "254", Name: "Cork Patrick St", City: "Cork"},
	{ID: "255", Name: "Galway Eyre Sq", City: "Galway"},
	{ID: "256", Name: "Limerick Crescent", City: "Limerick"},
	{ID: "301", Name: "Berlin Alexanderplatz", City: "Berlin", Kiosks: true},
	{ID: "302", Name: "Berlin Kurfürstendamm", City: "Berlin", Kiosks: true},
	{ID: "303", Name: "Berlin Friedrichstraße", City: "Berlin", Kiosks: true},
	{ID: "304", Name: "Berlin Schönhauser Allee", City: "Berlin", Kiosks: true},
	{ID: "305", Name: "Hamburg Mönckebergstraße", City: "Hamburg"},
	{ID: "306", Name: "München Marienplatz", City: "München"},
	{ID: "351", Name: "Amsterdam Kalverstraat", City: "Amsterdam", Kiosks: true},
	{ID: "352", Name: "Amsterdam Zuid", City: "Amsterdam", Kiosks: true},
	{ID: "353", Name: "Rotterdam Lijnbaan", City: "Rotterdam"},
	{ID: "354", Name: "Utrecht Hoog Catharijne", City: "Utrecht"},
}

func initStores(rng *rand.Rand) []*Store {
	var out []*Store
	for i := range storeList {
		s := storeList[i]
		switch s.ID[0] {
		case '2':
			if s.ID < "250" {
				s.Country, s.Zone, s.ZoneName, s.Currency = "GB", london, "Europe/London", "GBP"
			} else {
				s.Country, s.Zone, s.ZoneName, s.Currency = "IE", dublin, "Europe/Dublin", "EUR"
			}
		case '3':
			if s.ID < "350" {
				s.Country, s.Zone, s.ZoneName, s.Currency = "DE", berlin, "Europe/Berlin", "EUR"
			} else {
				s.Country, s.Zone, s.ZoneName, s.Currency = "NL", amsterdam, "Europe/Amsterdam", "EUR"
			}
		}
		s.Opened = fmt.Sprintf("20%02d-%02d-01", 18+rng.IntN(7), 1+rng.IntN(12))
		s.TillRate = 3.0 + rng.Float64()*3.0
		s.Basket = 450 + int64(rng.IntN(700))
		if s.ID == "214" {
			s.TillRate, s.Basket = 27.5, 520
		}
		switch s.ID {
		case "301", "302":
			s.Fw5 = time.Date(2026, 11, 26, 2, 0, 0, 0, time.UTC)
		case "303", "304", "351", "352":
			s.Fw5 = time.Date(2026, 11, 27, 2, 0, 0, 0, time.UTC)
		}
		out = append(out, &s)
	}
	return out
}

// Warehouse is a warehouse with its stock code.
type Warehouse struct {
	ID, Name, City, Country, Zone, Code string
}

var warehouses = []Warehouse{
	{"MAN1", "Manchester Trafford Park", "Manchester", "GB", "Europe/London", "W02"},
	{"BHX1", "Birmingham Hams Hall", "Birmingham", "GB", "Europe/London", "W05"},
	{"LEJ2", "Leipzig Schkeuditz", "Leipzig", "DE", "Europe/Berlin", "W07"},
	{"DUB1", "Dublin Ballycoolin", "Dublin", "IE", "Europe/Dublin", "W11"},
	{"RTM1", "Rotterdam Waalhaven", "Rotterdam", "NL", "Europe/Amsterdam", "W03"},
}

// murmur2 is Kafka's default partitioner hash.
func murmur2(data []byte) int32 {
	length := len(data)
	const seed uint32 = 0x9747b28c
	const m uint32 = 0x5bd1e995
	const r = 24
	h := seed ^ uint32(length)
	for i := 0; i < length/4; i++ {
		i4 := i * 4
		k := uint32(data[i4]) | uint32(data[i4+1])<<8 | uint32(data[i4+2])<<16 | uint32(data[i4+3])<<24
		k *= m
		k ^= k >> r
		k *= m
		h *= m
		h ^= k
	}
	switch length % 4 {
	case 3:
		h ^= uint32(data[(length&^3)+2]) << 16
		fallthrough
	case 2:
		h ^= uint32(data[(length&^3)+1]) << 8
		fallthrough
	case 1:
		h ^= uint32(data[length&^3])
		h *= m
	}
	h ^= h >> 13
	h *= m
	h ^= h >> 15
	return int32(h)
}

// partitionOf is Kafka's default partition of a key.
func partitionOf(key string, n int32) int32 {
	return (murmur2([]byte(key)) & 0x7fffffff) % n
}

// ids hands out unique random ids with a prefix and digit count.
type ids struct {
	rng    *rand.Rand
	prefix string
	min    int
	max    int
	used   map[int]bool
}

func newIDs(rng *rand.Rand, prefix string, min, max int, reserved ...int) *ids {
	x := &ids{rng: rng, prefix: prefix, min: min, max: max, used: map[int]bool{}}
	for _, r := range reserved {
		x.used[r] = true
	}
	return x
}

func (x *ids) next() string {
	for {
		n := x.min + x.rng.IntN(x.max-x.min)
		if !x.used[n] {
			x.used[n] = true
			return fmt.Sprintf("%s%d", x.prefix, n)
		}
	}
}

// days lists the UTC dates from start to the snapshot.
func days() []time.Time {
	var out []time.Time
	for d := start; d.Before(snapshot); d = d.AddDate(0, 0, 1) {
		out = append(out, d)
	}
	return out
}

func pick[T any](rng *rand.Rand, xs []T) T { return xs[rng.IntN(len(xs))] }

func sortedKeys[V any](m map[string]V) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func ms(t time.Time) int64 { return t.UnixMilli() }

func ptr[T any](v T) *T { return &v }
