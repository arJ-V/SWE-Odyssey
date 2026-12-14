package procs

// Reading a process's log back. Every process logs JSON lines through log/slog's JSONHandler
// (Main): {"time":"...","level":"INFO","msg":"...","service":"sy-orders",...}. ScanLog summarises
// the end of one log for tools that report on processes; people read the log itself.

import (
	"bufio"
	"bytes"
	"encoding/json"
	"io"
	"os"
	"strings"
	"time"
)

// LogLine is one parsed line of a log.
type LogLine struct {
	Time  time.Time
	Level string // DEBUG, INFO, WARN, ERROR
	Msg   string
	Attrs map[string]any // everything else on the line
}

// ParseLogLine parses one JSON log line. ok is false for a line that is not one (a panic's stack,
// output of a library that writes to stderr).
func ParseLogLine(line []byte) (LogLine, bool) {
	line = bytes.TrimSpace(line)
	if len(line) == 0 || line[0] != '{' {
		return LogLine{}, false
	}
	var raw map[string]any
	if err := json.Unmarshal(line, &raw); err != nil {
		return LogLine{}, false
	}
	l := LogLine{Attrs: map[string]any{}}
	for k, v := range raw {
		switch k {
		case "time":
			if s, ok := v.(string); ok {
				l.Time, _ = time.Parse(time.RFC3339Nano, s)
			}
		case "level":
			l.Level, _ = v.(string)
		case "msg":
			l.Msg, _ = v.(string)
		default:
			l.Attrs[k] = v
		}
	}
	if l.Level == "" && l.Msg == "" {
		return LogLine{}, false
	}
	l.Level = strings.ToUpper(l.Level)
	return l, true
}

// LogSummary is what the end of a log says.
type LogSummary struct {
	Path      string
	Size      int64
	Read      int64 // bytes read from the end
	Lines     int   // parsed lines
	Unparsed  int   // lines that are not JSON log lines
	ByLevel   map[string]int
	First     time.Time // the first and last parsed line's time
	Last      time.Time
	LastWarn  *LogLine // the last WARN line, and the last ERROR line
	LastError *LogLine
}

// Count returns the number of lines of a level.
func (s LogSummary) Count(level string) int { return s.ByLevel[strings.ToUpper(level)] }

// ScanLog reads the last tail bytes of a log (all of it when tail <= 0) and summarises them. A
// line cut by the start of the window is skipped.
func ScanLog(path string, tail int64) (LogSummary, error) {
	s := LogSummary{Path: path, ByLevel: map[string]int{}}
	f, err := os.Open(path)
	if err != nil {
		return s, err
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return s, err
	}
	s.Size = st.Size()
	start := int64(0)
	if tail > 0 && s.Size > tail {
		start = s.Size - tail
	}
	if _, err := f.Seek(start, io.SeekStart); err != nil {
		return s, err
	}
	s.Read = s.Size - start
	r := bufio.NewReaderSize(f, 64<<10)
	if start > 0 {
		if _, err := r.ReadBytes('\n'); err != nil {
			return s, nil
		}
	}
	for {
		line, err := r.ReadBytes('\n')
		if len(bytes.TrimSpace(line)) > 0 {
			if l, ok := ParseLogLine(line); ok {
				s.Lines++
				s.ByLevel[l.Level]++
				if !l.Time.IsZero() {
					if s.First.IsZero() {
						s.First = l.Time
					}
					s.Last = l.Time
				}
				switch l.Level {
				case "WARN":
					l := l
					s.LastWarn = &l
				case "ERROR":
					l := l
					s.LastError = &l
				}
			} else {
				s.Unparsed++
			}
		}
		if err == io.EOF {
			return s, nil
		}
		if err != nil {
			return s, err
		}
	}
}
