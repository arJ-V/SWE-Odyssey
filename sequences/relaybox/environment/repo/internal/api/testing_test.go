package api

import "sync"

// syncOnceForTests resets the importer's pacing so a test's RELAY_IMPORT_* settings apply.
func syncOnceForTests() sync.Once { return sync.Once{} }
