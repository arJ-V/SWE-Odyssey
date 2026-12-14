package portal

import (
	"context"
	"errors"
	"net/http"
	"regexp"
	"strings"
	"time"

	"github.com/google/uuid"

	"relaybox.invalid/relay/internal/store"
)

// Subscriptions in the portal, written through the same store functions as the Subscriptions API,
// so a change made here is versioned and recorded in the outbox exactly like one made there.

// Subscription is a subscription as the portal shows it.
type Subscription struct {
	ID          string    `json:"id"`
	EndpointID  string    `json:"endpoint_id"`
	Description string    `json:"description"`
	Paused      bool      `json:"paused"`
	Version     int64     `json:"version"`
	CreatedAt   time.Time `json:"created_at"`
	UpdatedAt   time.Time `json:"updated_at"`
}

func subscriptionJSON(s store.Subscription) Subscription {
	return Subscription{ID: s.ID, EndpointID: s.EndpointID, Description: s.Description, Paused: s.Paused,
		Version: s.Version, CreatedAt: s.CreatedAt, UpdatedAt: s.UpdatedAt}
}

var eventTypePattern = regexp.MustCompile(`^[a-z0-9_]+(\.[a-z0-9_]+)*$`)

func validEventType(t string) bool { return len(t) <= 128 && eventTypePattern.MatchString(t) }

func ownSubscription(ctx context.Context, q store.Querier, id string) (store.Subscription, error) {
	s, err := store.GetSubscription(ctx, q, id)
	if errors.Is(err, store.ErrNotFound) || (err == nil && s.TenantID != callerFrom(ctx).Tenant) {
		return store.Subscription{}, notFound("subscription", id)
	}
	return s, err
}

func (s *Server) listSubscriptions(w http.ResponseWriter, r *http.Request) (int, any, error) {
	limit, c, err := pageParams(r)
	if err != nil {
		return 0, nil, err
	}
	subs, err := store.ListSubscriptions(r.Context(), s.Pool, callerFrom(r.Context()).Tenant, c.After, limit)
	if err != nil {
		return 0, nil, err
	}
	endpoint := r.URL.Query().Get("endpoint_id")
	out := page[Subscription]{Items: []Subscription{}}
	for _, sub := range subs {
		if endpoint != "" && sub.EndpointID != endpoint {
			continue
		}
		out.Items = append(out.Items, subscriptionJSON(sub))
	}
	if len(subs) == limit {
		out.NextCursor = cursor{After: subs[len(subs)-1].ID}.encode()
	}
	return http.StatusOK, out, nil
}

type createSubscriptionBody struct {
	EndpointID  string `json:"endpoint_id"`
	Description string `json:"description"`
	Paused      bool   `json:"paused"`
}

func (s *Server) createSubscription(w http.ResponseWriter, r *http.Request) (int, any, error) {
	var in createSubscriptionBody
	if err := decode(r, &in); err != nil {
		return 0, nil, err
	}
	if len(in.Description) > 500 {
		return 0, nil, invalid("description", "at most 500 characters")
	}
	ctx := r.Context()
	var sub store.Subscription
	err := store.InTx(ctx, s.Pool, func(tx *store.Tx) error {
		if _, err := ownEndpoint(ctx, tx, in.EndpointID); err != nil {
			var p *Problem
			if errors.As(err, &p) {
				return invalid("endpoint_id", "no endpoint %s", in.EndpointID)
			}
			return err
		}
		var err error
		sub, err = store.CreateSubscription(ctx, tx, store.Subscription{
			ID: "sub_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:24], TenantID: callerFrom(ctx).Tenant,
			EndpointID: in.EndpointID, Description: in.Description, Paused: in.Paused})
		return err
	})
	if err != nil {
		return 0, nil, err
	}
	return http.StatusCreated, subscriptionJSON(sub), nil
}

func (s *Server) getSubscription(w http.ResponseWriter, r *http.Request) (int, any, error) {
	sub, err := ownSubscription(r.Context(), s.Pool, r.PathValue("id"))
	if err != nil {
		return 0, nil, err
	}
	return http.StatusOK, subscriptionJSON(sub), nil
}

type updateSubscriptionBody struct {
	EndpointID  *string `json:"endpoint_id"`
	Description *string `json:"description"`
	Paused      *bool   `json:"paused"`
}

func (s *Server) updateSubscription(w http.ResponseWriter, r *http.Request) (int, any, error) {
	var in updateSubscriptionBody
	if err := decode(r, &in); err != nil {
		return 0, nil, err
	}
	ctx := r.Context()
	var out store.Subscription
	err := store.InTx(ctx, s.Pool, func(tx *store.Tx) error {
		cur, err := ownSubscription(ctx, tx, r.PathValue("id"))
		if err != nil {
			return err
		}
		next, columns := cur, []string{}
		if in.EndpointID != nil && *in.EndpointID != cur.EndpointID {
			if _, err := ownEndpoint(ctx, tx, *in.EndpointID); err != nil {
				return invalid("endpoint_id", "no endpoint %s", *in.EndpointID)
			}
			next.EndpointID, columns = *in.EndpointID, append(columns, "endpoint_id")
		}
		if in.Description != nil {
			if len(*in.Description) > 500 {
				return invalid("description", "at most 500 characters")
			}
			next.Description, columns = *in.Description, append(columns, "description")
		}
		if in.Paused != nil {
			next.Paused, columns = *in.Paused, append(columns, "paused")
		}
		if len(columns) == 0 {
			out = cur
			return nil
		}
		out, err = store.UpdateSubscription(ctx, tx, next, columns)
		return err
	})
	if err != nil {
		return 0, nil, err
	}
	return http.StatusOK, subscriptionJSON(out), nil
}

func (s *Server) deleteSubscription(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	err := store.InTx(ctx, s.Pool, func(tx *store.Tx) error {
		cur, err := ownSubscription(ctx, tx, r.PathValue("id"))
		if err != nil {
			return err
		}
		return store.DeleteSubscription(ctx, tx, cur)
	})
	if err != nil {
		return 0, nil, err
	}
	return http.StatusNoContent, nil, nil
}
