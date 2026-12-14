package apierr

import (
	"errors"
	"testing"

	"google.golang.org/genproto/googleapis/rpc/errdetails"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

func violationsOf(t *testing.T, err error) []*errdetails.BadRequest_FieldViolation {
	t.Helper()
	st, ok := status.FromError(err)
	if !ok || st.Code() != codes.InvalidArgument {
		t.Fatalf("%v is not InvalidArgument", err)
	}
	for _, d := range st.Details() {
		if br, ok := d.(*errdetails.BadRequest); ok {
			return br.GetFieldViolations()
		}
	}
	t.Fatal("no BadRequest detail")
	return nil
}

func TestInvalidNamesTheField(t *testing.T) {
	vs := violationsOf(t, Invalid("subscription.endpoint_id", "no endpoint %s", "ep-1"))
	if len(vs) != 1 || vs[0].GetField() != "subscription.endpoint_id" || vs[0].GetDescription() != "no endpoint ep-1" {
		t.Fatalf("violations %v", vs)
	}
}

func TestViolationsKeepsEveryField(t *testing.T) {
	vs := violationsOf(t, Violations(Violation{Field: "a", Description: "x"}, Violation{Field: "b", Description: "y"}))
	if len(vs) != 2 || vs[1].GetField() != "b" {
		t.Fatalf("violations %v", vs)
	}
}

func TestCodes(t *testing.T) {
	cases := map[codes.Code]error{
		codes.NotFound:           NotFound("endpoint", "ep-1"),
		codes.FailedPrecondition: FailedPrecondition("key %s is revoked", "k"),
		codes.PermissionDenied:   PermissionDenied("not yours"),
	}
	for want, err := range cases {
		if got := status.Code(err); got != want {
			t.Errorf("%v: code %v, want %v", err, got, want)
		}
	}
}

func TestInternalHidesTheCause(t *testing.T) {
	err := Internal(errors.New("pq: relation \"secrets\" does not exist"))
	st, _ := status.FromError(err)
	if st.Code() != codes.Internal || st.Message() == "pq: relation \"secrets\" does not exist" {
		t.Fatalf("internal error leaked its cause: %v", err)
	}
	grpcErr := status.Error(codes.NotFound, "x")
	if Internal(grpcErr) != grpcErr {
		t.Fatal("a status error passes through unchanged")
	}
}
