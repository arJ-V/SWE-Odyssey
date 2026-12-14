// Package registry is the schema registry client (Redpanda's built-in registry, Confluent API),
// the repository's schema files and their lock (ADR 0001, 0016).
package registry

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"streamyard/pkg/kafkax"
)

// Client talks to the schema registry over HTTP with basic auth.
type Client struct {
	base string
	user string
	pass string
	http *http.Client
}

// New returns a client for an identity.
func New(id kafkax.Identity) *Client {
	return &Client{base: strings.TrimRight(id.SRURL, "/"), user: id.SRUser, pass: id.SRPass,
		http: &http.Client{Timeout: 20 * time.Second}}
}

// FromEnv returns a client for this process's identity.
func FromEnv() (*Client, error) {
	id, err := kafkax.FromEnv()
	if err != nil {
		return nil, err
	}
	return New(id), nil
}

// StatusError is a refusal by the registry: its HTTP status, error code and message.
type StatusError struct {
	Status  int
	Code    int    `json:"error_code"`
	Message string `json:"message"`
}

func (e *StatusError) Error() string {
	if e.Message == "" {
		return fmt.Sprintf("registry: HTTP %d", e.Status)
	}
	return fmt.Sprintf("registry: %s (HTTP %d, code %d)", e.Message, e.Status, e.Code)
}

// IsNotFound reports whether err is a 404 of the registry.
func IsNotFound(err error) bool {
	se, ok := err.(*StatusError)
	return ok && se.Status == http.StatusNotFound
}

// IsIncompatible reports whether err is the registry refusing a schema as incompatible.
func IsIncompatible(err error) bool {
	se, ok := err.(*StatusError)
	return ok && se.Status == http.StatusConflict
}

func (c *Client) do(ctx context.Context, method, path string, body, out any) error {
	var rd io.Reader
	if body != nil {
		b, err := json.Marshal(body)
		if err != nil {
			return err
		}
		rd = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(ctx, method, c.base+path, rd)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/vnd.schemaregistry.v1+json")
	req.Header.Set("Accept", "application/vnd.schemaregistry.v1+json")
	if c.user != "" {
		req.SetBasicAuth(c.user, c.pass)
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return fmt.Errorf("registry %s %s: %w", method, path, err)
	}
	defer resp.Body.Close()
	data, err := io.ReadAll(resp.Body)
	if err != nil {
		return err
	}
	if resp.StatusCode/100 != 2 {
		se := &StatusError{Status: resp.StatusCode}
		_ = json.Unmarshal(data, se)
		if se.Message == "" {
			se.Message = strings.TrimSpace(string(data))
		}
		return se
	}
	if out == nil {
		return nil
	}
	return json.Unmarshal(data, out)
}

// Subjects lists the registry's live subjects.
func (c *Client) Subjects(ctx context.Context) ([]string, error) {
	var out []string
	err := c.do(ctx, "GET", "/subjects", nil, &out)
	return out, err
}

// Versions lists a subject's live versions.
func (c *Client) Versions(ctx context.Context, subject string) ([]int, error) {
	var out []int
	err := c.do(ctx, "GET", "/subjects/"+url.PathEscape(subject)+"/versions", nil, &out)
	return out, err
}

// SchemaVersion is one version of a subject.
type SchemaVersion struct {
	Subject    string `json:"subject"`
	Version    int    `json:"version"`
	ID         int    `json:"id"`
	Schema     string `json:"schema"`
	SchemaType string `json:"schemaType,omitempty"`
}

// Version returns a version of a subject ("latest" through LatestVersion).
func (c *Client) Version(ctx context.Context, subject string, version int) (SchemaVersion, error) {
	var out SchemaVersion
	err := c.do(ctx, "GET", "/subjects/"+url.PathEscape(subject)+"/versions/"+strconv.Itoa(version), nil, &out)
	return out, err
}

// LatestVersion returns the latest live version of a subject.
func (c *Client) LatestVersion(ctx context.Context, subject string) (SchemaVersion, error) {
	var out SchemaVersion
	err := c.do(ctx, "GET", "/subjects/"+url.PathEscape(subject)+"/versions/latest", nil, &out)
	return out, err
}

// SchemaByID returns the schema text of a global schema id.
func (c *Client) SchemaByID(ctx context.Context, id int) (string, error) {
	var out struct {
		Schema string `json:"schema"`
	}
	err := c.do(ctx, "GET", "/schemas/ids/"+strconv.Itoa(id), nil, &out)
	return out.Schema, err
}

// SubjectVersion names a version of a subject.
type SubjectVersion struct {
	Subject string `json:"subject"`
	Version int    `json:"version"`
}

// SubjectsOfID returns the subject versions a schema id is registered under.
func (c *Client) SubjectsOfID(ctx context.Context, id int) ([]SubjectVersion, error) {
	var out []SubjectVersion
	err := c.do(ctx, "GET", "/schemas/ids/"+strconv.Itoa(id)+"/versions", nil, &out)
	return out, err
}

// Register registers a schema under a subject and returns its id. Registering a schema the
// subject already has returns the existing id.
func (c *Client) Register(ctx context.Context, subject, schema string) (int, error) {
	var out struct {
		ID int `json:"id"`
	}
	err := c.do(ctx, "POST", "/subjects/"+url.PathEscape(subject)+"/versions", map[string]string{"schema": schema}, &out)
	return out.ID, err
}

// Lookup returns the version of a subject that has exactly this schema.
func (c *Client) Lookup(ctx context.Context, subject, schema string) (SchemaVersion, error) {
	var out SchemaVersion
	err := c.do(ctx, "POST", "/subjects/"+url.PathEscape(subject), map[string]string{"schema": schema}, &out)
	return out, err
}

// Compatibility returns a subject's compatibility level, falling back to the global level.
func (c *Client) Compatibility(ctx context.Context, subject string) (string, error) {
	var out struct {
		Level string `json:"compatibilityLevel"`
	}
	err := c.do(ctx, "GET", "/config/"+url.PathEscape(subject)+"?defaultToGlobal=true", nil, &out)
	if IsNotFound(err) {
		err = c.do(ctx, "GET", "/config", nil, &out)
	}
	return out.Level, err
}

// SetCompatibility sets a subject's compatibility level.
func (c *Client) SetCompatibility(ctx context.Context, subject, level string) error {
	return c.do(ctx, "PUT", "/config/"+url.PathEscape(subject), map[string]string{"compatibility": level}, nil)
}

// CheckCompatible asks the registry whether a schema is compatible with the subject's latest
// version under the subject's level, with the registry's reasons when it is not.
func (c *Client) CheckCompatible(ctx context.Context, subject, schema string) (bool, []string, error) {
	var out struct {
		IsCompatible bool     `json:"is_compatible"`
		Messages     []string `json:"messages"`
	}
	err := c.do(ctx, "POST", "/compatibility/subjects/"+url.PathEscape(subject)+"/versions/latest?verbose=true",
		map[string]string{"schema": schema}, &out)
	if IsNotFound(err) {
		return true, nil, nil // no version yet: anything is compatible
	}
	return out.IsCompatible, out.Messages, err
}

// DeleteSubject soft-deletes every version of a subject.
func (c *Client) DeleteSubject(ctx context.Context, subject string) error {
	return c.do(ctx, "DELETE", "/subjects/"+url.PathEscape(subject), nil, nil)
}
