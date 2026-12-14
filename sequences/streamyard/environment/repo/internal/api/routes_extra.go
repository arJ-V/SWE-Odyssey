package api

// The resources added after the first release (docs/api.md, from "Paging and conditional
// requests" on). server.go's routes() registers the first release's resources through handle;
// these are registered through read (etag.go), which answers the same way and adds ETags and
// conditional GET, and the lists among them take cursors (pagination.go).
//
// Every route here is in docs/api.md (TestExtraRoutesAreDocumented). Patterns must not overlap a
// route of routes() or each other in a way net/http refuses (New panics on such a conflict, and
// every test that builds a server fails); a literal segment beside a wildcard one, like
// /v1/payments/summary beside /v1/payments/{id}, is fine: the literal wins.

import (
	"errors"

	"github.com/jackc/pgx/v5"
)

// extraRoute is a route of this file: its pattern, its cache policy and its handler.
type extraRoute struct {
	pattern string
	cache   cachePolicy
	handler handlerFunc
}

// extraRoutes lists the routes, in the order docs/api.md documents them.
func (s *Server) extraRoutes() []extraRoute {
	return []extraRoute{
		{"GET /readyz", noStore, s.ready},
		{"GET /v1/status", noStore, s.status},

		{"GET /v1/orders", revalidate, s.searchOrders},

		{"GET /v1/refunds", revalidate, s.listRefunds},
		{"GET /v1/refunds/{id}", settled, s.getRefund},

		{"GET /v1/payments", revalidate, s.listPayments},
		{"GET /v1/payments/summary", revalidate, s.paymentsSummary},
		{"GET /v1/payments/{id}", revalidate, s.getPayment},

		{"GET /v1/days/{day}", revalidate, s.dayAcrossStores},

		{"GET /v1/dead-letters/summary", revalidate, s.deadLetterSummary},
		{"GET /v1/dead-letters/{topic}/{partition}/{offset}", settled, s.getDeadLetter},

		{"GET /v1/finance/exports/{run}", revalidate, s.financeRun},
		{"GET /v1/finance/exports/{run}/file", settled, s.financeRunFile},
	}
}

// routesExtra registers extraRoutes. New calls it after routes().
func (s *Server) routesExtra() {
	for _, rt := range s.extraRoutes() {
		s.read(rt.pattern, rt.cache, rt.handler)
	}
}

// isNoRows reports whether a QueryRow found nothing.
func isNoRows(err error) bool { return errors.Is(err, pgx.ErrNoRows) }
