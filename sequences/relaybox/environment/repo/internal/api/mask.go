package api

import (
	"google.golang.org/protobuf/types/known/fieldmaskpb"

	"relaybox.invalid/relay/pkg/apierr"
)

// Update masks (docs/architecture.md, "Updates"): an Update rpc changes exactly the fields its
// update_mask names, and each path a client may name is mapped here to what it sets. A path that
// is not mapped is refused: InvalidArgument, field update_mask.

// subscriptionPaths maps UpdateSubscription's paths to subscriptions columns.
var subscriptionPaths = map[string]string{
	"description": "description",
	"paused":      "paused",
	"endpoint_id": "endpoint_id",
}

// endpointPaths maps UpdateEndpoint's paths to endpoints columns.
var endpointPaths = map[string]string{
	"url":         "url",
	"retry_tier":  "retry_tier",
	"description": "description",
	"disabled":    "disabled",
}

// maskColumns resolves an update mask against a path map.
func maskColumns(mask *fieldmaskpb.FieldMask, paths map[string]string) ([]string, error) {
	if mask == nil || len(mask.GetPaths()) == 0 {
		return nil, apierr.Invalid("update_mask", "names no field")
	}
	var columns []string
	seen := map[string]bool{}
	for _, p := range mask.GetPaths() {
		column, ok := paths[p]
		if !ok {
			return nil, apierr.Invalid("update_mask", "unknown path %q", p)
		}
		if !seen[column] {
			seen[column] = true
			columns = append(columns, column)
		}
	}
	return columns, nil
}

// masked reports whether the mask names path.
func masked(mask *fieldmaskpb.FieldMask, path string) bool {
	for _, p := range mask.GetPaths() {
		if p == path {
			return true
		}
	}
	return false
}
