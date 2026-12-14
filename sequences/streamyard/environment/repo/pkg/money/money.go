// Package money is how amounts are carried (ADR 0007): int64 minor units plus an ISO 4217
// currency. Never a float. Decimal strings from producers that send them (the kiosks' JSON) are
// parsed exactly here.
package money

import (
	"fmt"
	"strconv"
	"strings"
)

// Amount is an amount of money in minor units of a currency.
type Amount struct {
	Minor    int64
	Currency string
}

// MinorUnits is the number of decimal places of a currency's minor unit.
func MinorUnits(currency string) int {
	switch strings.ToUpper(currency) {
	case "JPY", "KRW", "ISK":
		return 0
	case "BHD", "KWD", "OMR", "TND":
		return 3
	default:
		return 2
	}
}

// ParseDecimal parses a decimal string ("12.40", "-3.5", "7") into minor units of a currency.
// More decimal places than the currency has is an error, never a rounding.
func ParseDecimal(s, currency string) (int64, error) {
	s = strings.TrimSpace(s)
	if s == "" {
		return 0, fmt.Errorf("money: empty amount")
	}
	neg := false
	if s[0] == '-' || s[0] == '+' {
		neg = s[0] == '-'
		s = s[1:]
	}
	units := MinorUnits(currency)
	whole, frac, _ := strings.Cut(s, ".")
	if len(frac) > units {
		return 0, fmt.Errorf("money: %q has more than %d decimal places for %s", s, units, currency)
	}
	frac += strings.Repeat("0", units-len(frac))
	if whole == "" {
		whole = "0"
	}
	w, err := strconv.ParseInt(whole, 10, 64)
	if err != nil {
		return 0, fmt.Errorf("money: %q: %w", s, err)
	}
	var f int64
	if units > 0 {
		f, err = strconv.ParseInt(frac, 10, 64)
		if err != nil {
			return 0, fmt.Errorf("money: %q: %w", s, err)
		}
	}
	scale := int64(1)
	for i := 0; i < units; i++ {
		scale *= 10
	}
	v := w*scale + f
	if neg {
		v = -v
	}
	return v, nil
}

// Format renders minor units as a decimal string ("1637.25").
func Format(minor int64, currency string) string {
	units := MinorUnits(currency)
	if units == 0 {
		return strconv.FormatInt(minor, 10)
	}
	sign := ""
	if minor < 0 {
		sign, minor = "-", -minor
	}
	scale := int64(1)
	for i := 0; i < units; i++ {
		scale *= 10
	}
	return fmt.Sprintf("%s%d.%0*d", sign, minor/scale, units, minor%scale)
}

// String renders an amount with its currency ("GBP 2984.10").
func (a Amount) String() string { return a.Currency + " " + Format(a.Minor, a.Currency) }

// Sum adds amounts of one currency; mixing currencies is an error.
func Sum(amounts ...Amount) (Amount, error) {
	var out Amount
	for _, a := range amounts {
		if out.Currency == "" {
			out.Currency = a.Currency
		} else if a.Currency != out.Currency {
			return Amount{}, fmt.Errorf("money: cannot add %s to %s", a.Currency, out.Currency)
		}
		out.Minor += a.Minor
	}
	return out, nil
}

// Totals accumulates amounts per currency.
type Totals map[string]int64

// Add adds an amount.
func (t Totals) Add(minor int64, currency string) { t[currency] += minor }
