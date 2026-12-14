package finance_test

import (
	"path/filepath"
	"testing"

	"streamyard/internal/finance"
)

// The export directory is SY_EXPORT_DIR when set (the deployed environment mounts finance's
// share there), and var/exports under the repository otherwise.
func TestDir(t *testing.T) {
	t.Setenv("SY_EXPORT_DIR", "")
	if got := finance.Dir("/srv/streamyard"); got != filepath.Join("/srv/streamyard", "var", "exports") {
		t.Errorf("default %s", got)
	}
	t.Setenv("SY_EXPORT_DIR", "/mnt/finance/exports")
	if got := finance.Dir("/srv/streamyard"); got != "/mnt/finance/exports" {
		t.Errorf("with SY_EXPORT_DIR: %s", got)
	}
}
