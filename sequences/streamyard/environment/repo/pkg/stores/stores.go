// Package stores is the store and warehouse directory (ADR 0012): the stores table (id, city,
// country, time zone, currency) and the warehouses table (our id, and the stock service's code
// for the warehouse). Both are maintained by ops steps; a process loads the directory at start
// and reloads it on demand.
package stores

import (
	_ "time/tzdata" // store zones resolve the same on every image

	"context"
	"fmt"
	"sort"
	"sync"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// Store is one store.
type Store struct {
	ID       string
	Name     string
	City     string
	Country  string
	Timezone string
	Currency string
	OpenedOn time.Time
	ClosedOn *time.Time
	zone     *time.Location
}

// Zone is the store's time zone.
func (s Store) Zone() *time.Location { return s.zone }

// Warehouse is one warehouse.
type Warehouse struct {
	ID        string
	Name      string
	City      string
	Country   string
	Timezone  string
	StockCode string
}

// Directory is the loaded directory.
type Directory struct {
	mu         sync.RWMutex
	pool       *pgxpool.Pool
	stores     map[string]Store
	warehouses map[string]Warehouse
	byCode     map[string]string
	loadedAt   time.Time
}

// Load reads the directory.
func Load(ctx context.Context, pool *pgxpool.Pool) (*Directory, error) {
	d := &Directory{pool: pool}
	return d, d.Reload(ctx)
}

// Reload reads the directory again.
func (d *Directory) Reload(ctx context.Context) error {
	stores := map[string]Store{}
	rows, err := d.pool.Query(ctx, `SELECT id, name, city, country, timezone, currency, opened_on, closed_on FROM stores`)
	if err != nil {
		return fmt.Errorf("stores: %w", err)
	}
	for rows.Next() {
		var s Store
		if err := rows.Scan(&s.ID, &s.Name, &s.City, &s.Country, &s.Timezone, &s.Currency, &s.OpenedOn, &s.ClosedOn); err != nil {
			rows.Close()
			return fmt.Errorf("stores: %w", err)
		}
		zone, err := time.LoadLocation(s.Timezone)
		if err != nil {
			rows.Close()
			return fmt.Errorf("stores: store %s: zone %q: %w", s.ID, s.Timezone, err)
		}
		s.zone = zone
		stores[s.ID] = s
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return err
	}
	warehouses := map[string]Warehouse{}
	byCode := map[string]string{}
	rows, err = d.pool.Query(ctx, `SELECT id, name, city, country, timezone, stock_code FROM warehouses`)
	if err != nil {
		return fmt.Errorf("warehouses: %w", err)
	}
	for rows.Next() {
		var w Warehouse
		if err := rows.Scan(&w.ID, &w.Name, &w.City, &w.Country, &w.Timezone, &w.StockCode); err != nil {
			rows.Close()
			return fmt.Errorf("warehouses: %w", err)
		}
		warehouses[w.ID] = w
		byCode[w.StockCode] = w.ID
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return err
	}
	d.mu.Lock()
	d.stores, d.warehouses, d.byCode, d.loadedAt = stores, warehouses, byCode, time.Now()
	d.mu.Unlock()
	return nil
}

// Store returns a store.
func (d *Directory) Store(id string) (Store, bool) {
	d.mu.RLock()
	defer d.mu.RUnlock()
	s, ok := d.stores[id]
	return s, ok
}

// Zone returns a store's time zone.
func (d *Directory) Zone(id string) (*time.Location, error) {
	s, ok := d.Store(id)
	if !ok {
		return nil, fmt.Errorf("stores: unknown store %q", id)
	}
	return s.zone, nil
}

// Stores returns every store, by id.
func (d *Directory) Stores() []Store {
	d.mu.RLock()
	defer d.mu.RUnlock()
	out := make([]Store, 0, len(d.stores))
	for _, s := range d.stores {
		out = append(out, s)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out
}

// Warehouse returns a warehouse by our id.
func (d *Directory) Warehouse(id string) (Warehouse, bool) {
	d.mu.RLock()
	defer d.mu.RUnlock()
	w, ok := d.warehouses[id]
	return w, ok
}

// WarehouseByStockCode returns the warehouse the stock service's code names.
func (d *Directory) WarehouseByStockCode(code string) (Warehouse, bool) {
	d.mu.RLock()
	defer d.mu.RUnlock()
	id, ok := d.byCode[code]
	if !ok {
		return Warehouse{}, false
	}
	return d.warehouses[id], true
}

// Warehouses returns every warehouse, by id.
func (d *Directory) Warehouses() []Warehouse {
	d.mu.RLock()
	defer d.mu.RUnlock()
	out := make([]Warehouse, 0, len(d.warehouses))
	for _, w := range d.warehouses {
		out = append(out, w)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out
}
