package api

import (
	"context"
	"errors"
	"time"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/replayjobs"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
)

// Replay jobs (ADR 0016) on the Admin service: created here, run by relay-jobs.

func replayJobPB(j replayjobs.Job) *relayv1.ReplayJob {
	out := &relayv1.ReplayJob{Id: j.ID, TenantId: j.TenantID, EndpointId: j.EndpointID, SubscriptionId: j.SubscriptionID,
		FromTime: ts(j.From), ToTime: ts(j.To), States: j.States, Status: j.Status, Matched: j.Matched,
		Replayed: j.Replayed, Reason: j.Reason, CreateTime: ts(j.CreatedAt), Error: j.Error}
	if j.FinishedAt != nil {
		out.FinishTime = ts(*j.FinishedAt)
	}
	return out
}

func (h *admin) CreateReplayJob(ctx context.Context, req *relayv1.CreateReplayJobRequest) (*relayv1.ReplayJob, error) {
	in := req.GetJob()
	tenant, err := auth.Tenant(ctx, "job.tenant_id", in.GetTenantId())
	if err != nil {
		return nil, err
	}
	spec := replayjobs.Spec{TenantID: tenant, EndpointID: in.GetEndpointId(), SubscriptionID: in.GetSubscriptionId(),
		States: in.GetStates(), Reason: in.GetReason(), CreatedBy: auth.KeyFrom(ctx).ID}
	if in.GetFromTime() != nil {
		spec.From = in.GetFromTime().AsTime()
	}
	if in.GetToTime() != nil {
		spec.To = in.GetToTime().AsTime()
	}
	j, err := replayjobs.Create(ctx, store.TxFrom(ctx), spec)
	switch {
	case errors.Is(err, store.ErrNotFound):
		return nil, apierr.NotFound("endpoint or subscription", in.GetEndpointId()+in.GetSubscriptionId())
	case err != nil:
		return nil, apierr.Invalid("job", "%v", err)
	}
	return replayJobPB(j), nil
}

func (h *admin) GetReplayJob(ctx context.Context, req *relayv1.GetReplayJobRequest) (*relayv1.ReplayJob, error) {
	j, err := replayjobs.Get(ctx, h.s.Pool, req.GetId())
	if err != nil {
		return nil, notFound(err, "replay job", req.GetId())
	}
	if err := auth.Owns(ctx, j.TenantID); err != nil {
		return nil, err
	}
	return replayJobPB(j), nil
}

func (h *admin) ListReplayJobs(ctx context.Context, req *relayv1.ListReplayJobsRequest) (*relayv1.ListReplayJobsResponse, error) {
	tenant := req.GetTenantId()
	if key := auth.KeyFrom(ctx); key.TenantID != "" {
		var err error
		if tenant, err = auth.Tenant(ctx, "tenant_id", tenant); err != nil {
			return nil, err
		}
	}
	size, token := page(req.GetPageSize(), req.GetPageToken())
	var before time.Time
	if token != "" {
		t, err := time.Parse(time.RFC3339Nano, token)
		if err != nil {
			return nil, apierr.Invalid("page_token", "not a token this call returned")
		}
		before = t
	}
	jobs, err := replayjobs.List(ctx, h.s.Pool, replayjobs.Filter{TenantID: tenant, Status: req.GetStatus(),
		Before: before, Limit: size})
	if err != nil {
		return nil, err
	}
	out := &relayv1.ListReplayJobsResponse{}
	for _, j := range jobs {
		out.Jobs = append(out.Jobs, replayJobPB(j))
	}
	if len(jobs) == size {
		out.NextPageToken = jobs[len(jobs)-1].CreatedAt.UTC().Format(time.RFC3339Nano)
	}
	return out, nil
}

func (h *admin) CancelReplayJob(ctx context.Context, req *relayv1.CancelReplayJobRequest) (*relayv1.ReplayJob, error) {
	var out *relayv1.ReplayJob
	err := store.InTx(ctx, h.s.Pool, func(tx *store.Tx) error {
		j, err := replayjobs.Get(ctx, tx, req.GetId())
		if err != nil {
			return notFound(err, "replay job", req.GetId())
		}
		if err := auth.Owns(ctx, j.TenantID); err != nil {
			return err
		}
		reason := req.GetReason()
		if reason == "" {
			reason = "by " + auth.KeyFrom(ctx).ID
		}
		j, err = replayjobs.Cancel(ctx, tx, req.GetId(), reason)
		if errors.Is(err, replayjobs.ErrNotOpen) {
			return apierr.FailedPrecondition("%v", err)
		}
		if err != nil {
			return err
		}
		out = replayJobPB(j)
		return nil
	})
	return out, err
}
