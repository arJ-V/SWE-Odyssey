package api

import (
	"context"
	"net"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/genproto/googleapis/rpc/errdetails"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/grpc/test/bufconn"
	"google.golang.org/protobuf/types/known/timestamppb"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/console"
	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/testdb"
	"relaybox.invalid/relay/pkg/sealbox"
)

// apiWorld is the real gRPC server (every interceptor) over an in-memory listener, on a test database.
type apiWorld struct {
	t      *testing.T
	pool   *pgxpool.Pool
	conn   *grpc.ClientConn
	ops    string // a platform key with every scope
	tenant string // t-acme's key
}

func newAPIWorld(t *testing.T) *apiWorld {
	t.Helper()
	pool := testdb.New(t)
	t.Setenv(sealbox.KeyEnv, strings.Repeat("7e", 32))
	ctx := context.Background()
	w := &apiWorld{t: t, pool: pool}
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := console.CreatePlan(ctx, tx, console.Plan{Name: "basic", Weight: 1}); err != nil {
			return err
		}
		for _, id := range []string{"t-acme", "t-other"} {
			if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: id, Name: id, Plan: "basic"}); err != nil {
				return err
			}
		}
		var all []string
		for _, s := range console.Scopes() {
			all = append(all, s.Scope)
		}
		var err error
		if _, w.ops, err = console.CreateKey(ctx, tx, console.KeySpec{Name: "ops", Scopes: all}); err != nil {
			return err
		}
		_, w.tenant, err = console.CreateKey(ctx, tx, console.KeySpec{TenantID: "t-acme",
			Scopes: []string{"events:write", "events:import", "usage:read", "audit:read", "audit:write", "deliveries:read", "deliveries:replay"}})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	srv, err := (&Server{Pool: pool, Sender: delivery.NewSender()}).GRPC()
	if err != nil {
		t.Fatal(err)
	}
	lis := bufconn.Listen(1 << 20)
	go func() { _ = srv.Serve(lis) }()
	t.Cleanup(srv.Stop)
	w.conn, err = grpc.NewClient("passthrough:///bufnet", grpc.WithTransportCredentials(insecure.NewCredentials()),
		grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) { return lis.DialContext(ctx) }))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { w.conn.Close() })
	return w
}

// as is a context with key's secret and, when id is not empty, a request id.
func as(key, id string) context.Context {
	md := metadata.Pairs("x-relay-key", key)
	if id != "" {
		md.Append("x-relay-request-id", id)
	}
	return metadata.NewOutgoingContext(context.Background(), md)
}

func TestConsoleKeysThroughTheAPI(t *testing.T) {
	w := newAPIWorld(t)
	c := relayv1.NewConsoleClient(w.conn)
	created, err := c.CreateKey(as(w.ops, uuid.NewString()), &relayv1.CreateKeyRequest{TenantId: "t-other",
		Scopes: []string{"events:write"}, Description: "producer"})
	if err != nil || !strings.HasPrefix(created.GetSecret(), console.SecretPrefix) {
		t.Fatalf("create: %v, %v", created, err)
	}
	if _, err := c.CreateKey(as(w.ops, uuid.NewString()), &relayv1.CreateKeyRequest{TenantId: "t-other",
		Scopes: []string{"tenants:admin"}}); status.Code(err) != codes.InvalidArgument {
		t.Fatalf("a platform scope on a tenant's key: %v", err)
	}
	if _, err := c.CreateKey(as(w.ops, ""), &relayv1.CreateKeyRequest{Scopes: []string{"events:write"}}); status.Code(err) != codes.InvalidArgument {
		t.Fatalf("an idempotent call without a request id: %v", err)
	}
	if _, err := c.CreateKey(as(w.tenant, uuid.NewString()), &relayv1.CreateKeyRequest{Scopes: []string{"events:write"}}); status.Code(err) != codes.PermissionDenied {
		t.Fatalf("a tenant's key making keys: %v", err)
	}
	list, err := c.ListKeys(as(w.ops, ""), &relayv1.ListKeysRequest{TenantId: "t-other"})
	if err != nil || len(list.GetKeys()) != 1 || list.GetKeys()[0].GetDescription() != "producer" {
		t.Fatalf("list: %v, %v", list, err)
	}
	opsKey, err := store.KeyBySecret(context.Background(), w.pool, w.ops)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := c.RevokeKey(as(w.ops, uuid.NewString()), &relayv1.RevokeKeyRequest{KeyId: opsKey.ID}); status.Code(err) != codes.FailedPrecondition {
		t.Fatalf("a key revoking itself: %v", err)
	}
	revoked, err := c.RevokeKey(as(w.ops, uuid.NewString()), &relayv1.RevokeKeyRequest{KeyId: created.GetKey().GetId(), Note: "test"})
	if err != nil || revoked.GetRevokeTime() == nil {
		t.Fatalf("revoke: %v, %v", revoked, err)
	}
	tenants, err := c.ListTenants(as(w.ops, ""), &relayv1.ListTenantsRequest{PageSize: 1})
	if err != nil || len(tenants.GetTenants()) != 1 || tenants.GetNextPageToken() == "" {
		t.Fatalf("tenants page: %v, %v", tenants, err)
	}
}

func TestAuditSinkTokenSurvivesAReplayedRequest(t *testing.T) {
	w := newAPIWorld(t)
	c := relayv1.NewAuditExportClient(w.conn)
	id := uuid.NewString()
	req := &relayv1.CreateSinkRequest{Sink: &relayv1.AuditSink{Url: "https://siem.acme.example/in", Format: "jsonl"}}
	first, err := c.CreateSink(as(w.tenant, id), req)
	if err != nil || !strings.HasPrefix(first.GetToken(), "ast_") || first.GetSink().GetTenantId() != "t-acme" {
		t.Fatalf("create: %v, %v", first, err)
	}
	again, err := c.CreateSink(as(w.tenant, id), req)
	if err != nil || again.GetToken() != first.GetToken() || again.GetSink().GetId() != first.GetSink().GetId() {
		t.Fatalf("a repeated request id must return the stored response: %v, %v", again, err)
	}
	var stored []byte
	if err := w.pool.QueryRow(context.Background(), `SELECT response_sealed FROM idempotency_keys WHERE request_id = $1`, id).
		Scan(&stored); err != nil || len(stored) == 0 || strings.Contains(string(stored), first.GetToken()) {
		t.Fatalf("the stored response holds a secret, so it is sealed: %v", err)
	}
	sinks, err := c.ListSinks(as(w.tenant, ""), &relayv1.ListSinksRequest{})
	if err != nil || len(sinks.GetSinks()) != 1 {
		t.Fatalf("list: %v, %v", sinks, err)
	}
}

func TestImportPacesWithRetryInfo(t *testing.T) {
	t.Setenv("RELAY_IMPORT_RATE", "50")
	t.Setenv("RELAY_IMPORT_BURST", "500")
	importerOnce = syncOnceForTests()
	w := newAPIWorld(t)
	c := relayv1.NewEventsClient(w.conn)
	batch := func(n int) []*relayv1.Event {
		out := make([]*relayv1.Event, n)
		for i := range out {
			out[i] = &relayv1.Event{Type: "order.created", PayloadJson: `{"n":1}`,
				OccurredAt: timestamppb.New(testdb.Epoch.Add(-48 * time.Hour))}
		}
		return out
	}
	first, err := c.Import(as(w.tenant, uuid.NewString()), &relayv1.ImportRequest{Events: batch(500), ImportId: "acme-2025"})
	if err != nil || len(first.GetEventIds()) != 500 || first.GetImportId() != "acme-2025" {
		t.Fatalf("first batch: %v", err)
	}
	_, err = c.Import(as(w.tenant, uuid.NewString()), &relayv1.ImportRequest{Events: batch(100), ImportId: "acme-2025"})
	st, _ := status.FromError(err)
	if st.Code() != codes.ResourceExhausted {
		t.Fatalf("over the pace: %v", err)
	}
	var retry *errdetails.RetryInfo
	for _, d := range st.Details() {
		if ri, ok := d.(*errdetails.RetryInfo); ok {
			retry = ri
		}
	}
	if retry == nil || retry.GetRetryDelay().AsDuration() <= 0 {
		t.Fatalf("no RetryInfo: %v", st.Details())
	}
	if _, err := c.Import(as(w.tenant, uuid.NewString()), &relayv1.ImportRequest{
		Events: []*relayv1.Event{{Type: "order.created", OccurredAt: timestamppb.New(testdb.Epoch.Add(time.Hour))}}}); status.Code(err) != codes.InvalidArgument {
		t.Fatalf("an event in the future: %v", err)
	}
	if _, err := c.Import(as(w.tenant, uuid.NewString()), &relayv1.ImportRequest{
		Events: []*relayv1.Event{{TenantId: "t-other", Type: "a.b", OccurredAt: timestamppb.New(testdb.Epoch)}}}); status.Code(err) != codes.PermissionDenied {
		t.Fatalf("importing for another tenant: %v", err)
	}
}

func TestUsageIsTheCallersOwn(t *testing.T) {
	w := newAPIWorld(t)
	ctx := context.Background()
	if _, err := w.pool.Exec(ctx, `INSERT INTO usage_days (tenant_id, day, first_attempts) VALUES
		('t-acme', $1, 10), ('t-other', $1, 99)`, testdb.Epoch.Format("2006-01-02")); err != nil {
		t.Fatal(err)
	}
	c := relayv1.NewMeterClient(w.conn)
	own, err := c.GetUsage(as(w.tenant, ""), &relayv1.GetUsageRequest{})
	if err != nil || len(own.GetDays()) != 1 || own.GetDays()[0].GetFirstAttempts() != 10 {
		t.Fatalf("own usage: %v, %v", own, err)
	}
	if _, err := c.GetUsage(as(w.tenant, ""), &relayv1.GetUsageRequest{TenantId: "t-other"}); status.Code(err) != codes.PermissionDenied {
		t.Fatalf("another tenant's usage: %v", err)
	}
	all, err := c.GetUsage(as(w.ops, ""), &relayv1.GetUsageRequest{})
	if err != nil || len(all.GetDays()) != 2 {
		t.Fatalf("a platform key reads everyone's: %v, %v", all, err)
	}
	if _, err := c.ListUsageExports(as(w.tenant, ""), &relayv1.ListUsageExportsRequest{}); status.Code(err) != codes.PermissionDenied {
		t.Fatalf("exports with a tenant's key: %v", err)
	}
}

func TestReplayJobLifecycle(t *testing.T) {
	w := newAPIWorld(t)
	ctx := context.Background()
	if err := store.InTx(ctx, w.pool, func(tx *store.Tx) error {
		_, err := store.CreateEndpoint(ctx, tx, store.Endpoint{ID: "ep-1", TenantID: "t-acme", URL: "https://x.example/",
			RetryTier: "standard"}, "whsec_x")
		return err
	}); err != nil {
		t.Fatal(err)
	}
	c := relayv1.NewAdminClient(w.conn)
	job, err := c.CreateReplayJob(as(w.tenant, uuid.NewString()), &relayv1.CreateReplayJobRequest{Job: &relayv1.ReplayJob{
		EndpointId: "ep-1", FromTime: timestamppb.New(testdb.Epoch.Add(-time.Hour)), ToTime: timestamppb.New(testdb.Epoch),
		Reason: "case 9"}})
	if err != nil || job.GetStatus() != "pending" || job.GetStates()[0] != "dead" {
		t.Fatalf("create: %v, %v", job, err)
	}
	if _, err := c.GetReplayJob(as(w.tenant, ""), &relayv1.GetReplayJobRequest{Id: job.GetId()}); err != nil {
		t.Fatalf("get: %v", err)
	}
	cancelled, err := c.CancelReplayJob(as(w.tenant, ""), &relayv1.CancelReplayJobRequest{Id: job.GetId(), Reason: "wrong window"})
	if err != nil || cancelled.GetStatus() != "cancelled" {
		t.Fatalf("cancel: %v, %v", cancelled, err)
	}
	if _, err := c.CancelReplayJob(as(w.tenant, ""), &relayv1.CancelReplayJobRequest{Id: job.GetId()}); status.Code(err) != codes.FailedPrecondition {
		t.Fatalf("cancelling twice: %v", err)
	}
	if _, err := c.CreateReplayJob(as(w.tenant, uuid.NewString()), &relayv1.CreateReplayJobRequest{Job: &relayv1.ReplayJob{
		EndpointId: "ep-1", FromTime: timestamppb.New(testdb.Epoch.Add(-time.Hour)), ToTime: timestamppb.New(testdb.Epoch)}}); status.Code(err) != codes.InvalidArgument {
		t.Fatalf("a job without a reason: %v", err)
	}
}
