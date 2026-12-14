// Package apierr builds the API's errors. An invalid request is InvalidArgument with a
// google.rpc.BadRequest whose field violations name each offending field by its path
// ("subscription.description", "update_mask", "endpoint.url"); clients show them next to the
// field. Every handler reports bad input through Invalid or Violations, never with a bare status.
package apierr

import (
	"fmt"
	"strings"

	"google.golang.org/genproto/googleapis/rpc/errdetails"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

// Violation is one bad field.
type Violation struct {
	Field       string
	Description string
}

// Invalid is InvalidArgument for one field: "<field>: <description>".
func Invalid(field, format string, args ...any) error {
	return Violations(Violation{Field: field, Description: fmt.Sprintf(format, args...)})
}

// Violations is InvalidArgument for every bad field at once.
func Violations(vs ...Violation) error {
	if len(vs) == 0 {
		return nil
	}
	parts := make([]string, 0, len(vs))
	br := &errdetails.BadRequest{}
	for _, v := range vs {
		parts = append(parts, v.Field+": "+v.Description)
		br.FieldViolations = append(br.FieldViolations, &errdetails.BadRequest_FieldViolation{
			Field: v.Field, Description: v.Description,
		})
	}
	st := status.New(codes.InvalidArgument, strings.Join(parts, "; "))
	if withDetails, err := st.WithDetails(br); err == nil {
		st = withDetails
	}
	return st.Err()
}

// NotFound is NotFound for a kind of object and its id.
func NotFound(kind, id string) error {
	return status.Errorf(codes.NotFound, "%s %q not found", kind, id)
}

// FailedPrecondition is FailedPrecondition with a reason.
func FailedPrecondition(format string, args ...any) error {
	return status.Errorf(codes.FailedPrecondition, format, args...)
}

// PermissionDenied is PermissionDenied with a reason.
func PermissionDenied(format string, args ...any) error {
	return status.Errorf(codes.PermissionDenied, format, args...)
}

// Internal passes an API error through and hides any other cause from the caller (the server
// logs it).
func Internal(err error) error {
	if err == nil {
		return nil
	}
	if s, ok := status.FromError(err); ok && s.Code() != codes.Unknown {
		return err
	}
	return status.Error(codes.Internal, "internal error")
}
