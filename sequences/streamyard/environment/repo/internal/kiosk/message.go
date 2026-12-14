// Package kiosk reads the kiosks' JSON order messages from orders.json (sy-kiosk-json, and the
// orders decoder's fallback for values without the Avro header).
//
// A message is one of
//
//	{"type":"placed","order_id":"O-…","store":"901","kiosk":"K901-02","at":"2025-06-02 18:04:12",
//	 "currency":"GBP","items":[{"sku":"SKU-10293","qty":2,"price":"3.49"}],"total":"6.98"}
//	{"type":"cancelled","order_id":"O-…","store":"901","kiosk":"K901-02","at":"2025-06-02 18:20:01"}
//
// Prices are decimal strings in the store's currency; see localtime.go for "at".
package kiosk

import (
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"streamyard/pkg/money"
)

// Message types.
const (
	Placed    = "placed"
	Cancelled = "cancelled"
)

// Item is one line of a placed message.
type Item struct {
	SKU   string `json:"sku"`
	Qty   int    `json:"qty"`
	Price string `json:"price"`
}

// Message is a kiosk JSON message.
type Message struct {
	Type     string `json:"type"`
	OrderID  string `json:"order_id"`
	Store    string `json:"store"`
	Kiosk    string `json:"kiosk"`
	At       string `json:"at"`
	Currency string `json:"currency"`
	Items    []Item `json:"items"`
	Total    string `json:"total"`
	Coupon   string `json:"coupon,omitempty"`
}

// ErrInvalid is a message that parses but cannot be landed.
var ErrInvalid = errors.New("invalid kiosk message")

// Parse parses and checks a message.
func Parse(value []byte) (Message, error) {
	var m Message
	dec := json.NewDecoder(strings.NewReader(string(value)))
	if err := dec.Decode(&m); err != nil {
		return m, fmt.Errorf("kiosk json: %w", err)
	}
	if m.OrderID == "" || m.Store == "" || m.At == "" {
		return m, fmt.Errorf("%w: order_id, store and at are required", ErrInvalid)
	}
	switch m.Type {
	case Placed:
		if len(m.Items) == 0 || m.Currency == "" {
			return m, fmt.Errorf("%w: a placed message needs items and a currency", ErrInvalid)
		}
	case Cancelled:
	default:
		return m, fmt.Errorf("%w: unknown type %q", ErrInvalid, m.Type)
	}
	return m, nil
}

// Line is an item in minor units.
type Line struct {
	SKU            string
	Qty            int
	UnitPriceMinor int64
	LineTotalMinor int64
}

// Lines converts the items of a placed message to minor units.
func (m Message) Lines() ([]Line, error) {
	out := make([]Line, 0, len(m.Items))
	for i, it := range m.Items {
		if it.Qty <= 0 || it.SKU == "" {
			return nil, fmt.Errorf("%w: item %d needs a sku and a positive qty", ErrInvalid, i+1)
		}
		p, err := money.ParseDecimal(it.Price, m.Currency)
		if err != nil {
			return nil, fmt.Errorf("%w: item %d: %v", ErrInvalid, i+1, err)
		}
		out = append(out, Line{SKU: it.SKU, Qty: it.Qty, UnitPriceMinor: p, LineTotalMinor: p * int64(it.Qty)})
	}
	return out, nil
}

// TotalMinor is the message's total in minor units, checked against its lines.
func (m Message) TotalMinor(lines []Line) (int64, error) {
	t, err := money.ParseDecimal(m.Total, m.Currency)
	if err != nil {
		return 0, fmt.Errorf("%w: total: %v", ErrInvalid, err)
	}
	var sum int64
	for _, l := range lines {
		sum += l.LineTotalMinor
	}
	if sum != t {
		return 0, fmt.Errorf("%w: total %s does not match its items (%s)", ErrInvalid, m.Total, money.Format(sum, m.Currency))
	}
	return t, nil
}

// When is the message's time as an instant: see OccurredAt.
func (m Message) When(zone *time.Location) (time.Time, error) {
	return OccurredAt(m.At, zone)
}
