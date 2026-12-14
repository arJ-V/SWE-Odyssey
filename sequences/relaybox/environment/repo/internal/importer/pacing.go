package importer

import (
	"math"
	"time"
)

// Pacing: an import may store at most Rate events per second on average, with bursts up to Burst
// (a token bucket per import, refilled in real time: pacing protects the system's write load, which
// does not follow the platform clock). A batch takes as many tokens as it has events; a batch that
// does not fit is refused whole, with how long until it would fit.

// Pacing is an import's budget.
type Pacing struct {
	Rate  float64 // events per second
	Burst float64 // the bucket's size; also the largest batch that can ever pass
}

// DefaultPacing is what relay-api uses unless RELAY_IMPORT_RATE / RELAY_IMPORT_BURST say otherwise.
var DefaultPacing = Pacing{Rate: 200, Burst: 2000}

// refill returns the tokens in a bucket that held tokens at last, at now.
func (p Pacing) refill(tokens float64, last, now time.Time) float64 {
	if now.Before(last) {
		return tokens
	}
	return math.Min(p.Burst, tokens+now.Sub(last).Seconds()*p.Rate)
}

// take tries to take n tokens at now from a bucket that held tokens at last. It returns the tokens
// left, and, when n does not fit, how long until it would.
func (p Pacing) take(tokens float64, last, now time.Time, n int) (left float64, wait time.Duration) {
	have := p.refill(tokens, last, now)
	need := float64(n)
	if need <= have {
		return have - need, 0
	}
	if p.Rate <= 0 {
		return have, time.Duration(math.MaxInt64)
	}
	missing := need - have
	return have, time.Duration(math.Ceil(missing/p.Rate*1000)) * time.Millisecond
}

// valid reports whether the pacing can ever pass a batch of n.
func (p Pacing) valid(n int) bool { return p.Rate > 0 && float64(n) <= p.Burst }
