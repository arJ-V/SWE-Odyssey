package s3api

import (
	"encoding/json"
	"net/http"
	"time"
)

// AdminHandler serves the store's local control socket (a Unix socket on the container's tmpfs,
// reachable only inside the container, i.e. through `docker exec ... blobstore reset`):
//
//	POST /reset[?keep_keys=1]   restore the seed in place; answers {"ok", "digest", "seed_digest", "ms"}
func (s *Server) AdminHandler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/reset", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			http.Error(w, "POST only", http.StatusMethodNotAllowed)
			return
		}
		started := time.Now()
		digest, err := s.Reset(r.URL.Query().Get("keep_keys") == "1")
		out := map[string]any{"ok": err == nil && digest == s.seedDigest, "digest": digest, "seed_digest": s.seedDigest,
			"ms": float64(time.Since(started).Microseconds()) / 1000}
		if err != nil {
			out["error"] = err.Error()
		}
		w.Header().Set("Content-Type", "application/json")
		if out["ok"] != true {
			w.WriteHeader(http.StatusInternalServerError)
		}
		json.NewEncoder(w).Encode(out)
	})
	return mux
}
