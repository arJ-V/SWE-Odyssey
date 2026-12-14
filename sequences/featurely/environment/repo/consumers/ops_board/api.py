"""The board's HTTP API and page server: `featctl run ops_board serve` (job ops-board, ADR 0015).

Read-only, GET and HEAD only, JSON unless the path says otherwise:

    GET /                         the board page (?desk=<id>)
    GET /zones/<zone>             a zone's page
    GET /healthz                  {"ok": true|false, "online_store": ..., "directory_problems": n}
    GET /v1/board                 the board (?desk=&area=&level=), as `run ops_board board --json`
    GET /v1/board.csv             the board's rows as CSV (same filters)
    GET /v1/zones                 the zone directory, desks and zones
    GET /v1/zones/<zone>          a zone: its directory entry, its row, its neighbours' rows, today's
                                  snapshots
    GET /v1/desks                 the desks with their totals
    GET /v1/history               the board's snapshots of a UTC day (?day=YYYY-MM-DD&zone=)
    GET /v1/directory/problems    what `run ops_board check` reports

Dispatch's board web page (`ops_board_web`, registry/consumers.yaml) reads the counters itself with
clients/ts/featread (ADR 0013) and the directory from /v1/zones; everything else that wants the
board (the floor's screens, the desks' bots) uses this API, not Redis.

Responses carry an ETag (a hash of the body) and honour If-None-Match; Cache-Control is the page's
refresh. A board is read from the online store at most once per `api.cache_seconds` per process,
measured with a monotonic timer (not the house clock: the sandbox pins that, and a cache must still
expire there). The process is a consumer like the others: no write to the store, no other ref.

BoardService is the whole API without sockets (tests call `respond` directly); serve() puts it behind
the standard library's threading HTTP server, with the snapshot recorder beside it.
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import io
import json
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from consumers.ops_board import board as board_module
from consumers.ops_board import directory as directory_module
from consumers.ops_board import history, page
from featurely import clock
from featurely.errors import FeaturelyError

FILTERS = {"desk", "area", "level"}
CSV_FIELDS = ("zone", "name", "desk", "area", "orders", "level", "busy_at", "listed", "status",
              "day_pace", "recent_pace", "projected")


@dataclasses.dataclass
class Response:
    status: int
    body: bytes
    content_type: str = "application/json"
    headers: dict = dataclasses.field(default_factory=dict)


class HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _json(data, status: int = 200) -> Response:
    return Response(status, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode())


def _html(text: str, status: int = 200) -> Response:
    return Response(status, text.encode(), "text/html; charset=utf-8")


class BoardService:
    """The API over one config, one directory and one board reader.

    `reader(at_most_every)` is how a board is obtained (default: board.read through the SDK);
    `timer` measures the cache's age (default time.monotonic); `cfg` locates the history.
    """

    def __init__(self, cfg, conf: board_module.BoardConfig, directory: directory_module.Directory, *,
                 client=None, timer=time.monotonic, registry=None) -> None:
        self.cfg = cfg
        self.conf = conf
        self.directory = directory
        self.client = client
        self.timer = timer
        self.registry = registry if registry is not None else getattr(client, "registry", None)
        self._lock = threading.Lock()
        self._cached: tuple[float, board_module.Board] | None = None
        self.reads = 0

    # --- the board, cached ---------------------------------------------------------------------
    def board(self, *, fresh: bool = False) -> board_module.Board:
        with self._lock:
            now = self.timer()
            if not fresh and self._cached is not None and now - self._cached[0] < self.conf.cache_seconds:
                return self._cached[1]
            current = board_module.read(self.cfg, self.conf, directory=self.directory, client=self._client())
            self.reads += 1
            self._cached = (now, current)
            return current

    def _client(self):
        if self.client is None:
            from featurely.sdk import FeatureClient
            self.client = FeatureClient(self.cfg)
            self.registry = self.client.registry
        return self.client

    def problems(self) -> list[directory_module.Problem]:
        return directory_module.problems(self.directory, self.registry, today=clock.now().date())

    # --- requests ------------------------------------------------------------------------------
    def respond(self, method: str, target: str, headers: dict | None = None) -> Response:
        """The response to `method target` (target is the path with its query)."""
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        try:
            if method not in ("GET", "HEAD"):
                raise HttpError(405, f"{method} is not served: the board is read-only")
            parsed = urllib.parse.urlsplit(target)
            query = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items()}
            response = self._route(parsed.path.rstrip("/") or "/", query)
        except HttpError as exc:
            response = self._error(exc.status, exc.message, target)
        except FeaturelyError as exc:
            response = self._error(503, f"the board cannot be read: {exc}", target)
        if response.status == 405:
            response.headers["Allow"] = "GET, HEAD"
        if response.status == 200:
            tag = '"' + hashlib.sha256(response.body).hexdigest()[:32] + '"'
            response.headers["ETag"] = tag
            response.headers["Cache-Control"] = f"max-age={self.conf.refresh_seconds}"
            if headers.get("if-none-match") == tag:
                response = Response(304, b"", response.content_type, {"ETag": tag})
        if method == "HEAD":
            response.headers["Content-Length"] = str(len(response.body))
            response = dataclasses.replace(response, body=b"")
        return response

    def _error(self, status: int, message: str, target: str) -> Response:
        if target.startswith("/v1/") or target.startswith("/healthz"):
            return _json({"error": message, "status": status}, status)
        return _html(page.render_error(status, message), status)

    def _route(self, path: str, query: dict) -> Response:
        if path == "/":
            self._only(query, {"desk"})
            desk = self._desk(query.get("desk"))
            return _html(page.render_board(self.board(), self.directory, refresh=self.conf.refresh_seconds,
                                           desk=desk))
        if path.startswith("/zones/"):
            self._only(query, set())
            return _html(self._zone_page(path.removeprefix("/zones/")))
        if path == "/healthz":
            return self._health()
        if path == "/v1/board":
            return _json(self._filtered(query).as_dict())
        if path == "/v1/board.csv":
            return Response(200, self._csv(self._filtered(query)).encode(), "text/csv; charset=utf-8")
        if path == "/v1/zones":
            self._only(query, set())
            return _json(self.directory.as_dict())
        if path.startswith("/v1/zones/"):
            self._only(query, set())
            return _json(self.zone(path.removeprefix("/v1/zones/")))
        if path == "/v1/desks":
            self._only(query, set())
            totals = {t.key: t.as_dict() for t in self.board().desks}
            return _json({"desks": [{**d.as_dict(), "totals": totals.get(d.id)}
                                    for d in self.directory.desks.values()]})
        if path == "/v1/history":
            self._only(query, {"day", "zone"})
            return _json(self._history(query))
        if path == "/v1/directory/problems":
            self._only(query, set())
            return _json({"problems": [p.as_dict() for p in self.problems()]})
        raise HttpError(404, f"no such page or resource: {path}")

    # --- pieces ---------------------------------------------------------------------------------
    @staticmethod
    def _only(query: dict, allowed: set) -> None:
        unknown = sorted(set(query) - allowed)
        if unknown:
            raise HttpError(400, f"unknown parameter(s) {', '.join(unknown)}"
                                 + (f"; this takes {', '.join(sorted(allowed))}" if allowed else ""))

    def _desk(self, desk: str | None) -> str | None:
        if desk in (None, ""):
            return None
        if desk not in self.directory.desks:
            raise HttpError(404, f"no desk {desk!r} (desks: {', '.join(self.directory.desks)})")
        return desk

    def _filtered(self, query: dict) -> board_module.Board:
        self._only(query, FILTERS)
        level = query.get("level") or None
        if level is not None and level not in board_module.LEVELS:
            raise HttpError(400, f"level {level!r} is not one of {', '.join(board_module.LEVELS)}")
        area = query.get("area") or None
        if area is not None and area not in self.directory.areas():
            current = self.board()
            if area not in {r.area for r in current.rows}:
                raise HttpError(404, f"no area {area!r}")
        return self.board().only(desk=self._desk(query.get("desk")), area=area, level=level)

    @staticmethod
    def _csv(current: board_module.Board) -> str:
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=CSV_FIELDS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for row in current.rows:
            writer.writerow({k: ("" if v is None else v) for k, v in row.as_dict().items()})
        return out.getvalue()

    def _zone_parts(self, zone_id: str):
        current = self.board()
        row = current.row(zone_id)
        zone = self.directory.zone(zone_id)
        if row is None and zone is None:
            raise HttpError(404, f"no zone {zone_id!r} on the board or in the directory")
        if row is None:
            # In the directory but not on the board today: retired, or not opened yet.
            when = "is retired" if zone.status == "retired" else "does not run today"
            raise HttpError(404, f"zone {zone_id} {when} (the directory has it; /v1/zones)")
        neighbours = [current.row(n) for n in (zone.neighbours if zone else ())]
        day = history.read_day(self.cfg, current.at.date())
        return current, row, zone, [n for n in neighbours if n is not None], day

    def zone(self, zone_id: str) -> dict:
        current, row, zone, neighbours, day = self._zone_parts(zone_id)
        return {
            "at": clock.iso(current.at), "ref": board_module.REF, "row": row.as_dict(),
            "directory": zone.as_dict() if zone else None,
            "neighbours": [n.as_dict() for n in neighbours],
            "today": [{"at": clock.iso(t), "orders": n} for t, n in day.series(zone_id)],
        }

    def _zone_page(self, zone_id: str) -> str:
        current, row, zone, neighbours, day = self._zone_parts(zone_id)
        desk = self.directory.desk(zone.desk) if zone else None
        return page.render_zone(row, zone, desk, day.series(zone_id), neighbours,
                                refresh=self.conf.refresh_seconds)

    def _history(self, query: dict) -> dict:
        text = query.get("day") or clock.now().date().isoformat()
        try:
            day = clock.parse(f"{text}T00:00:00Z").date()
        except ValueError as exc:
            raise HttpError(400, f"day {text!r} is not YYYY-MM-DD") from exc
        found = history.read_day(self.cfg, day)
        zone = query.get("zone") or None
        if zone is not None:
            return {"day": day.isoformat(), "zone": zone, "unreadable_lines": found.unreadable,
                    "series": [{"at": clock.iso(t), "orders": n} for t, n in found.series(zone)]}
        return {"day": day.isoformat(), "unreadable_lines": found.unreadable,
                "snapshots": [s.as_dict() for s in found.snapshots]}

    def _health(self) -> Response:
        out = {"ok": True, "online_store": "ok", "directory_problems": len(self.problems())}
        try:
            current = self.board()
            out["zones"] = len(current.rows)
            out["at"] = clock.iso(current.at)
        except Exception as exc:  # the health check reports any failure to read, whatever it is
            out.update(ok=False, online_store=f"{type(exc).__name__}: {exc}")
        return _json(out, 200 if out["ok"] else 503)


# --- the snapshot recorder ---------------------------------------------------------------------------

class Recorder:
    """Records the board every `every` (a timedelta) until stopped, and prunes the history once a
    day. Each pass reads a fresh board (not the API's cached one) at the house clock."""

    def __init__(self, service: BoardService, every, *, log=None) -> None:
        self.service = service
        self.every = every
        self.stop = threading.Event()
        self.log = log or (lambda line: print(line, file=sys.stderr, flush=True))
        self._pruned_on = None

    def once(self):
        current = self.service.board(fresh=True)
        written = history.record(self.service.cfg, current.zones_json(), current.at)
        day = current.at.date()
        if self._pruned_on != day:
            removed = history.prune(self.service.cfg, self.service.conf.history_days, day)
            self._pruned_on = day
            if removed:
                self.log(f"ops_board: pruned {len(removed)} history file(s)")
        return written

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                self.once()
            except Exception as exc:  # a failed pass is logged and retried at the next one
                self.log(f"ops_board: snapshot failed: {type(exc).__name__}: {exc}")
            self.stop.wait(self.every.total_seconds())


# --- the server ---------------------------------------------------------------------------------------

def handler_for(service: BoardService):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ops_board/1"

        def _send(self) -> None:
            response = service.respond(self.command, self.path, dict(self.headers.items()))
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            if "Content-Length" not in response.headers:
                self.send_header("Content-Length", str(len(response.body)))
            for name, value in response.headers.items():
                self.send_header(name, value)
            self.end_headers()
            if response.body:
                self.wfile.write(response.body)

        do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = _send

        def log_message(self, fmt, *args) -> None:  # one line per request, on stderr
            sys.stderr.write(f"ops_board: {self.address_string()} {fmt % args}\n")

    return Handler


def make_server(service: BoardService, host: str, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), handler_for(service))
    server.daemon_threads = True
    return server


def serve(service: BoardService, host: str, port: int, *, snapshot_every=None) -> int:
    server = make_server(service, host, port)
    recorder = None
    if snapshot_every is not None:
        recorder = Recorder(service, snapshot_every)
        threading.Thread(target=recorder.run, name="ops-board-snapshots", daemon=True).start()
    bound = server.server_address
    print(f"ops_board: serving on http://{bound[0]}:{bound[1]}/ (snapshots "
          f"{'every ' + str(snapshot_every) if snapshot_every else 'off'}); running until interrupted",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if recorder is not None:
            recorder.stop.set()
        server.server_close()
    return 0
