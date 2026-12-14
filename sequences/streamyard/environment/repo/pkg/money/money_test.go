package money_test

import (
	"math/rand"
	"strings"
	"testing"

	"streamyard/pkg/money"
)

// Money (ADR 0007): int64 minor units and an ISO currency, never a float. Decimal strings are
// parsed exactly; a string with more places than the currency has is refused, never rounded.

func TestMinorUnits(t *testing.T) {
	for cur, want := range map[string]int{
		"EUR": 2, "GBP": 2, "USD": 2, "SEK": 2, "CHF": 2, "eur": 2,
		"JPY": 0, "KRW": 0, "ISK": 0, "jpy": 0,
		"BHD": 3, "KWD": 3, "OMR": 3, "TND": 3,
		"": 2, "XXX": 2,
	} {
		if got := money.MinorUnits(cur); got != want {
			t.Errorf("MinorUnits(%q) = %d, want %d", cur, got, want)
		}
	}
}

func TestParseDecimal(t *testing.T) {
	cases := []struct {
		in, cur string
		want    int64
	}{
		{"12.40", "EUR", 1240},
		{"12.4", "EUR", 1240},
		{"12", "EUR", 1200},
		{"0.05", "GBP", 5},
		{".5", "GBP", 50},
		{"7.", "GBP", 700},
		{"-3.5", "EUR", -350},
		{"+3.50", "EUR", 350},
		{"  19.99 ", "EUR", 1999},
		{"0", "EUR", 0},
		{"-0.00", "EUR", 0},
		{"1500", "JPY", 1500},
		{"1.250", "BHD", 1250},
		{"1.25", "KWD", 1250},
		{"92233720368547758.07", "EUR", 9223372036854775807},
	}
	for _, c := range cases {
		got, err := money.ParseDecimal(c.in, c.cur)
		if err != nil || got != c.want {
			t.Errorf("ParseDecimal(%q, %s) = %d, %v; want %d", c.in, c.cur, got, err, c.want)
		}
	}
}

func TestParseDecimalRefusesRatherThanRounds(t *testing.T) {
	cases := []struct{ in, cur string }{
		{"12.345", "EUR"},
		{"0.001", "GBP"},
		{"1.5", "JPY"},
		{"1.2345", "BHD"},
	}
	for _, c := range cases {
		got, err := money.ParseDecimal(c.in, c.cur)
		if err == nil {
			t.Errorf("ParseDecimal(%q, %s) = %d; more places than %s has must be an error", c.in, c.cur, got, c.cur)
			continue
		}
		if !strings.Contains(err.Error(), "decimal places") {
			t.Errorf("ParseDecimal(%q, %s) error %q does not say why", c.in, c.cur, err)
		}
	}
}

func TestParseDecimalRefusesWhatIsNotADecimal(t *testing.T) {
	for _, in := range []string{"", "   ", "abc", "1,50", "1.2.3", "1e3", "€5", "5 EUR", "0x10", "12.4a"} {
		if got, err := money.ParseDecimal(in, "EUR"); err == nil {
			t.Errorf("ParseDecimal(%q) = %d, want an error", in, got)
		}
	}
}

func TestParseDecimalRefusesOverflow(t *testing.T) {
	if got, err := money.ParseDecimal("99999999999999999999", "EUR"); err == nil {
		t.Errorf("ParseDecimal of 20 digits = %d, want an error", got)
	}
}

func TestFormat(t *testing.T) {
	cases := []struct {
		minor int64
		cur   string
		want  string
	}{
		{163725, "EUR", "1637.25"},
		{5, "GBP", "0.05"},
		{-350, "EUR", "-3.50"},
		{-5, "EUR", "-0.05"},
		{0, "EUR", "0.00"},
		{1500, "JPY", "1500"},
		{-1500, "JPY", "-1500"},
		{1250, "BHD", "1.250"},
		{7, "KWD", "0.007"},
	}
	for _, c := range cases {
		if got := money.Format(c.minor, c.cur); got != c.want {
			t.Errorf("Format(%d, %s) = %q, want %q", c.minor, c.cur, got, c.want)
		}
	}
}

func TestFormatAndParseRoundTrip(t *testing.T) {
	r := rand.New(rand.NewSource(7))
	for _, cur := range []string{"EUR", "GBP", "JPY", "BHD"} {
		for i := 0; i < 2000; i++ {
			minor := r.Int63n(1_000_000_000_000) - 500_000_000_000
			if i < 50 {
				minor = int64(i - 25)
			}
			s := money.Format(minor, cur)
			back, err := money.ParseDecimal(s, cur)
			if err != nil || back != minor {
				t.Fatalf("%s: %d formatted as %q parsed back as %d, %v", cur, minor, s, back, err)
			}
		}
	}
}

func TestAmountString(t *testing.T) {
	if got := (money.Amount{Minor: 298410, Currency: "GBP"}).String(); got != "GBP 2984.10" {
		t.Errorf("String() = %q", got)
	}
	if got := (money.Amount{Minor: 980, Currency: "JPY"}).String(); got != "JPY 980" {
		t.Errorf("String() = %q", got)
	}
}

func TestSum(t *testing.T) {
	got, err := money.Sum(money.Amount{Minor: 1999, Currency: "EUR"}, money.Amount{Minor: -500, Currency: "EUR"},
		money.Amount{Minor: 1, Currency: "EUR"})
	if err != nil || got != (money.Amount{Minor: 1500, Currency: "EUR"}) {
		t.Errorf("Sum = %v, %v", got, err)
	}
	if got, err := money.Sum(); err != nil || got != (money.Amount{}) {
		t.Errorf("Sum() = %v, %v; want the zero amount", got, err)
	}
}

func TestSumRefusesMixedCurrencies(t *testing.T) {
	_, err := money.Sum(money.Amount{Minor: 100, Currency: "EUR"}, money.Amount{Minor: 100, Currency: "GBP"})
	if err == nil || !strings.Contains(err.Error(), "cannot add GBP to EUR") {
		t.Errorf("Sum(EUR, GBP) = %v, want a refusal", err)
	}
}

func TestTotalsKeepCurrenciesApart(t *testing.T) {
	tot := money.Totals{}
	tot.Add(1240, "EUR")
	tot.Add(500, "GBP")
	tot.Add(-240, "EUR")
	tot.Add(0, "SEK")
	if tot["EUR"] != 1000 || tot["GBP"] != 500 {
		t.Errorf("totals %v", tot)
	}
	if v, ok := tot["SEK"]; !ok || v != 0 {
		t.Errorf("a currency added with zero is listed with zero: %v", tot)
	}
}
