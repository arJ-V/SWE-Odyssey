package kiosk

import (
	"fmt"
	"time"
)

// The kiosks write "at" as the wall-clock time of the store, with no zone: the kiosk's own clock
// is set to the store's local time, and its JSON message format has no offset. A time is
// therefore read in the store's zone (pkg/stores), which also gets the summer-time changes right
// as long as the kiosk's clock followed them. An ambiguous wall time (the repeated hour in
// October) is taken as the first occurrence.
const layout = "2006-01-02 15:04:05"

// OccurredAt converts a kiosk wall-clock time into an instant, in the store's zone.
func OccurredAt(at string, zone *time.Location) (time.Time, error) {
	if zone == nil {
		return time.Time{}, fmt.Errorf("kiosk time %q: no zone for the store", at)
	}
	t, err := time.ParseInLocation(layout, at, zone)
	if err != nil {
		return time.Time{}, fmt.Errorf("kiosk time %q: %w", at, err)
	}
	return t.UTC(), nil
}
