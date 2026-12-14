package pg

// What a Postgres error means for the caller. A sink decides from it whether a failed write is
// worth retrying (the runner retries transient errors, ADR 0002) or says something about the
// record itself (a constraint the record breaks: consume.Permanent with reason invalid). The
// codes are SQLSTATEs (https://www.postgresql.org/docs/current/errcodes-appendix.html).

import (
	"context"
	"errors"
	"io"
	"net"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// SQLSTATEs the code branches on.
const (
	CodeUniqueViolation      = "23505"
	CodeForeignKeyViolation  = "23503"
	CodeNotNullViolation     = "23502"
	CodeCheckViolation       = "23514"
	CodeExclusionViolation   = "23P01"
	CodeSerializationFailure = "40001"
	CodeDeadlockDetected     = "40P01"
	CodeLockNotAvailable     = "55P03"
	CodeQueryCanceled        = "57014"
	CodeAdminShutdown        = "57P01"
	CodeCrashShutdown        = "57P02"
	CodeCannotConnectNow     = "57P03"
	CodeTooManyConnections   = "53300"
	CodeUndefinedTable       = "42P01"
	CodeUndefinedColumn      = "42703"
	CodeInvalidTextRep       = "22P02"
	CodeNumericOutOfRange    = "22003"
	CodeStringTooLong        = "22001"
	CodeInvalidDatetime      = "22007"
	CodeDatetimeOverflow     = "22008"
	CodeReadOnlyTransaction  = "25006"
)

// Code returns the SQLSTATE of a Postgres error in err's chain, or "".
func Code(err error) string {
	var pe *pgconn.PgError
	if errors.As(err, &pe) {
		return pe.Code
	}
	return ""
}

// IsNoRows reports a query that returned no row.
func IsNoRows(err error) bool { return errors.Is(err, pgx.ErrNoRows) }

// IsSerialization reports a transaction that lost to a concurrent one and can be run again
// from the start: a serialization failure or a deadlock.
func IsSerialization(err error) bool {
	c := Code(err)
	return c == CodeSerializationFailure || c == CodeDeadlockDetected
}

// IsDataError reports an error about the values written (class 22, data exception, and class 23,
// integrity constraint violation): the same write fails again however often it is retried.
func IsDataError(err error) bool {
	c := Code(err)
	return strings.HasPrefix(c, "22") || strings.HasPrefix(c, "23")
}

// IsTransient reports an error that a later attempt may not meet: the connection or the server
// going away, the pool or server out of connections, a lock or statement timeout, a serialization
// failure or deadlock. A data error, a missing table or column, a syntax error is not transient;
// neither is the caller's own context ending.
func IsTransient(err error) bool {
	if err == nil {
		return false
	}
	if errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) {
		return false
	}
	switch c := Code(err); {
	case c == "":
	case IsSerialization(err):
		return true
	case strings.HasPrefix(c, "08"): // connection exception
		return true
	case c == CodeAdminShutdown, c == CodeCrashShutdown, c == CodeCannotConnectNow,
		c == CodeTooManyConnections, c == CodeLockNotAvailable, c == CodeQueryCanceled:
		return true
	default:
		return false
	}
	if pgconn.SafeToRetry(err) || pgconn.Timeout(err) {
		return true
	}
	var ne net.Error
	if errors.As(err, &ne) {
		return true
	}
	var ce *pgconn.ConnectError
	if errors.As(err, &ce) {
		return true
	}
	return errors.Is(err, io.EOF) || errors.Is(err, io.ErrUnexpectedEOF) || errors.Is(err, net.ErrClosed)
}

// Describe is a one-line account of a Postgres error for logs and dead letters: its SQLSTATE,
// message, and the table, column and constraint it names.
func Describe(err error) string {
	var pe *pgconn.PgError
	if !errors.As(err, &pe) {
		if err == nil {
			return ""
		}
		return err.Error()
	}
	var b strings.Builder
	b.WriteString(pe.Code)
	b.WriteString(": ")
	b.WriteString(pe.Message)
	for _, kv := range [][2]string{{"table", pe.TableName}, {"column", pe.ColumnName}, {"constraint", pe.ConstraintName}} {
		if kv[1] != "" {
			b.WriteString(" (")
			b.WriteString(kv[0])
			b.WriteByte(' ')
			b.WriteString(kv[1])
			b.WriteByte(')')
		}
	}
	return b.String()
}
