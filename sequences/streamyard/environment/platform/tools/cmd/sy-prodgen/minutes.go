package main

import (
	"sort"
	"time"
)

type minuteKey struct {
	store  string
	minute int64 // unix milliseconds of the minute's start (never a time.Time: equal instants can differ as map keys)
}

// MinuteResult is the per-minute truth and the late records.
type MinuteResult struct {
	totals      map[minuteKey]*dayTotal
	late        []*Sale
	undecodable []*Sale
	naiveLate   int // late records if occurred_at were taken as given
}

// normalized is when a sale happened as the payload says it, read correctly: kiosk firmware below
// 5.0 writes the store's wall-clock time labelled UTC.
func normalized(s *Sale) time.Time {
	if s.Channel == "KIOSK" && !s.JSON && s.Firmware != "" && s.Firmware < "5" {
		wall := s.Occurred
		return time.Date(wall.Year(), wall.Month(), wall.Day(), wall.Hour(), wall.Minute(), wall.Second(), wall.Nanosecond(), s.Store.Zone).UTC()
	}
	return s.Occurred
}

// minuteTruth runs order-minutes as it should run: from the first offset at or after the 18th by
// broker time, per-partition watermarks over normalized event time, grace 120 s.
func (w *World) minuteTruth(normalize bool) MinuteResult {
	res := MinuteResult{totals: map[minuteKey]*dayTotal{}}
	byPart := map[int32][]*Sale{}
	for _, s := range w.sales {
		if !s.JSON {
			byPart[s.Partition] = append(byPart[s.Partition], s)
		}
	}
	const grace = 120 * time.Second
	for p, list := range byPart {
		sort.Slice(list, func(i, j int) bool { return list[i].Offset < list[j].Offset })
		from := w.v2.offsetAt(p, seekPoint)
		var wm time.Time
		for _, s := range list {
			if s.Offset < from {
				continue
			}
			if s.Truncated {
				res.undecodable = append(res.undecodable, s)
				continue
			}
			e := s.Occurred
			if normalize {
				e = normalized(s)
			}
			m := e.Truncate(time.Minute)
			if !wm.IsZero() && !wm.Before(m.Add(time.Minute+grace)) {
				res.late = append(res.late, s)
				continue
			}
			k := minuteKey{s.Store.ID, m.UnixMilli()}
			t := res.totals[k]
			if t == nil {
				t = &dayTotal{}
				res.totals[k] = t
			}
			t.orders++
			t.gross += s.Total
			if e.After(wm) {
				wm = e
			}
		}
	}
	return res
}
