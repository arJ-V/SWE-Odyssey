package main

import (
	"strings"
	"testing"
)

// --diff takes two run ids; anything else is refused before the database is opened.
func TestParsePair(t *testing.T) {
	if a, b, err := parsePair("11, 12"); err != nil || a != 11 || b != 12 {
		t.Fatalf("11,12: %d %d %v", a, b, err)
	}
	for _, bad := range []string{"", "11", "11,12,13", "11,x", "0,12", "-1,12"} {
		if _, _, err := parsePair(bad); err == nil {
			t.Errorf("%q accepted", bad)
		}
	}
}

// The read-only modes exclude each other, and --run belongs to --check. Without any of them the
// command exports, as before they existed.
func TestModes(t *testing.T) {
	set := func(check bool, run, show int64, diff string) {
		*checkFlag, *runFlag, *showFlag, *diffFlag = check, run, show, diff
	}
	defer set(false, 0, 0, "")
	set(false, 0, 0, "")
	if readOnly() || modeError() != nil {
		t.Fatal("no mode: export")
	}
	for _, tc := range []struct {
		check     bool
		run, show int64
		diff      string
		want      string
	}{
		{true, 0, 0, "", ""},
		{true, 12, 0, "", ""},
		{false, 0, 12, "", ""},
		{false, 0, 0, "11,12", ""},
		{true, 0, 12, "", "one of"},
		{false, 0, 12, "11,12", "one of"},
		{false, 12, 0, "", "--run goes with --check"},
		{false, 12, 0, "11,12", "--run goes with --check"},
	} {
		set(tc.check, tc.run, tc.show, tc.diff)
		err := modeError()
		if (tc.want == "") != (err == nil) || (err != nil && !strings.Contains(err.Error(), tc.want)) {
			t.Errorf("%+v: %v, want %q", tc, err, tc.want)
		}
	}
}
