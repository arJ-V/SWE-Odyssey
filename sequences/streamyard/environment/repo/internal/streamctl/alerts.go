package streamctl

// `streamctl alerts`: deploy/alerts.yaml, checked (pkg/metrics LoadAlerts), and with --scrape the
// alerts evaluated against a running process: its /metrics endpoint (SY_METRICS_ADDR, ADR 0022)
// is read twice, --over apart, and each expression is evaluated over the two scrapes as the
// platform's monitoring would (rate and increase over the interval, counter restarts included).
// It says whether an alert's condition holds now; the platform still waits the alert's `for`.

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	"streamyard/pkg/metrics"
)

func init() {
	register("alerts", "deploy/alerts.yaml checked; with --scrape URL [--over D], evaluated against a process's /metrics", runAlerts)
}

func runAlerts(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("alerts")
	scrape := fs.String("scrape", "", "a process's metrics endpoint (http://127.0.0.1:9101/metrics)")
	over := fs.Duration("over", 30*time.Second, "time between the two scrapes")
	if _, err := parse(fs, args); err != nil {
		return err
	}
	alerts, err := metrics.LoadAlerts(c.repo())
	if err != nil {
		return err
	}
	if *scrape == "" {
		for _, a := range alerts {
			c.printf("%-20s %-7s for %-4s %s\n", a.Name, a.Severity, a.For, a.Expr)
		}
		c.printf("alerts: %d, valid (%s)\n", len(alerts), metrics.AlertsPath)
		return nil
	}
	if *over <= 0 {
		return usage("--over must be positive")
	}
	before, err := scrapeOnce(ctx, *scrape)
	if err != nil {
		return err
	}
	start := time.Now()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-time.After(*over):
	}
	after, err := scrapeOnce(ctx, *scrape)
	if err != nil {
		return err
	}
	elapsed := time.Since(start)
	firing := 0
	for _, a := range alerts {
		expr, err := metrics.ParseExpr(a.Expr)
		if err != nil {
			return err
		}
		fired, err := expr.Eval(before, after, elapsed)
		if err != nil {
			c.printf("%-20s error   %v\n", a.Name, err)
			continue
		}
		if len(fired) == 0 {
			c.printf("%-20s ok\n", a.Name)
			continue
		}
		firing++
		for _, f := range fired {
			c.printf("%-20s HOLDS   %s = %s (%s)\n", a.Name, f.Series, metrics.FormatValue(f.Value), a.Summary)
		}
	}
	c.printf("alerts: %d of %d hold over %s at %s\n", firing, len(alerts), elapsed.Round(time.Second), *scrape)
	return nil
}

func scrapeOnce(ctx context.Context, url string) ([]metrics.Family, error) {
	rctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(rctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(io.LimitReader(resp.Body, 200))
		return nil, fmt.Errorf("alerts: %s: HTTP %d %s", url, resp.StatusCode, strings.TrimSpace(string(body)))
	}
	return metrics.ParseText(resp.Body)
}
