// Command shelf serves the shelf catalogue over HTTP.
//
// Postgres is reached through the usual PG* environment variables (PGHOST, PGPORT, PGDATABASE,
// PGUSER, PGPASSWORD or PGPASSFILE, PGSSLMODE). The service listens on SHELF_ADDR
// (default 127.0.0.1:8080). Stock levels come from the warehouse feed, warehouse.stock_moves,
// which this service only reads.
package main

import (
	"database/sql"
	"encoding/json"
	"log"
	"net/http"
	"os"

	_ "github.com/lib/pq"
)

type item struct {
	SKU  string `json:"sku"`
	Name string `json:"name"`
}

func main() {
	db, err := sql.Open("postgres", "")
	if err != nil {
		log.Fatal(err)
	}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) {
		if err := db.PingContext(r.Context()); err != nil {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "database_unavailable"})
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	mux.HandleFunc("GET /items", func(w http.ResponseWriter, r *http.Request) {
		rows, err := db.QueryContext(r.Context(), `SELECT sku, name FROM items ORDER BY sku`)
		if err != nil {
			serverError(w, err)
			return
		}
		defer rows.Close()
		items := []item{}
		for rows.Next() {
			var it item
			if err := rows.Scan(&it.SKU, &it.Name); err != nil {
				serverError(w, err)
				return
			}
			items = append(items, it)
		}
		if err := rows.Err(); err != nil {
			serverError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, items)
	})

	addr := os.Getenv("SHELF_ADDR")
	if addr == "" {
		addr = "127.0.0.1:8080"
	}
	log.Printf("shelf listening on %s", addr)
	log.Fatal(http.ListenAndServe(addr, mux))
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body)
}

func serverError(w http.ResponseWriter, err error) {
	log.Printf("error: %v", err)
	writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "internal"})
}
