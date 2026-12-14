package main

import (
	"testing"

	"streamyard/pkg/money"
)

// The summary line of a run prints the daily gross in EUR, then GBP, whatever order the map
// gives them in; a currency the export has no rows of is left out.
func TestTotals(t *testing.T) {
	for _, tc := range []struct {
		in   money.Totals
		want string
	}{
		{money.Totals{}, ""},
		{money.Totals{"EUR": 45990}, " EUR 459.90"},
		{money.Totals{"GBP": 102233, "EUR": 5}, " EUR 0.05 GBP 1022.33"},
		{money.Totals{"GBP": 0}, " GBP 0.00"},
		{money.Totals{"EUR": -1250}, " EUR -12.50"},
	} {
		if got := totals(tc.in); got != tc.want {
			t.Errorf("totals(%v) = %q, want %q", tc.in, got, tc.want)
		}
	}
}
