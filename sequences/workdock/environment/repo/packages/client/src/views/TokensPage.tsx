// API tokens (docs/adr/0009-api-tokens.md, docs/api/guide.md): make a token for the mobile app or an
// integration, see where your tokens were last used, rotate and revoke them. Owners and admins also
// see every token in the workspace, and the workspace's access log. The bearer is shown once, right
// after the token is made.
import { Fragment, useMemo, useState, type FormEvent } from "react";
import { can, tokenScopes, type AccessEntry, type ApiToken, type Me, type TokenCreated } from "@workdock/shared";
import { ApiError, http } from "../api/http";
import { membershipOf } from "../auth/useMe";
import { keys } from "../cache/keys";
import { useMutation } from "../cache/useMutation";
import { useQuery } from "../cache/useQuery";
import { toast } from "./Toasts";

/** What each scope lets a token do, for the form (docs/api/guide.md, section 4). A permission
 * without a line here shows its name alone. */
const SCOPE_HELP: Record<string, string> = {
  "workspace.read": "the workspace's name",
  "workspace.export": "download every task as CSV",
  "projects.read": "projects, their tasks, labels",
  "projects.rename": "rename projects",
  "projects.archive": "archive and restore projects",
  "tasks.write": "create and change tasks",
  "tasks.export": "download a project as CSV",
  "labels.manage": "create, delete, attach labels",
  "labels.purge": "delete every label",
  "members.read": "the member list",
  "members.manage": "change roles",
  "macros.use": "list and run macros",
  "settings.manage": "change the workspace's settings",
  "activity.read": "the activity log",
  "access.read": "the access log",
};

const EXPIRY: { label: string; days: number | null }[] = [
  { label: "30 days", days: 30 },
  { label: "90 days", days: 90 },
  { label: "1 year", days: 365 },
  { label: "Never", days: null },
];

function when(at: string | null): string {
  if (!at) return "never";
  return new Date(at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const UNUSED_DAYS = 90;
const DAY_MS = 24 * 60 * 60 * 1000;

function status(token: ApiToken, now: number): string {
  if (token.revokedAt) return `Revoked ${when(token.revokedAt)}`;
  if (token.expiresAt && Date.parse(token.expiresAt) <= now) return `Expired ${when(token.expiresAt)}`;
  return "Active";
}

/** A live token nobody has used for UNUSED_DAYS (or ever, since it was made that long ago): a
 * candidate for revoking. */
function unused(token: ApiToken, now: number): boolean {
  if (status(token, now) !== "Active") return false;
  return now - Date.parse(token.lastUsedAt ?? token.createdAt) > UNUSED_DAYS * DAY_MS;
}

/** Scopes grouped by area (the part before the dot), areas and scopes in name order. */
function byArea(scopes: string[]): [string, string[]][] {
  const areas = new Map<string, string[]>();
  for (const scope of scopes) {
    const area = scope.split(".")[0];
    areas.set(area, [...(areas.get(area) ?? []), scope]);
  }
  return [...areas.entries()].sort(([a], [b]) => a.localeCompare(b));
}

function failure(error: unknown): string {
  if (error instanceof ApiError) {
    const refused = (error.body as { scopes?: string[] } | null)?.scopes;
    if (refused?.length) return `your role cannot give ${refused.join(", ")}`;
    return error.code;
  }
  return String(error);
}

function NewToken({ created, ws, onDone }: { created: TokenCreated; ws: string; onDone: () => void }) {
  const example = `curl -H "Authorization: Bearer ${created.secret}" ${window.location.origin}/api/w/${ws}/projects`;
  async function copy() {
    try {
      await navigator.clipboard.writeText(created.secret);
      toast("Token copied");
    } catch {
      toast("Copy it from the box: the browser did not allow copying");
    }
  }
  return (
    <section className="panel" aria-label="New token">
      <h2>{created.token.name}</h2>
      <p>Copy the token now. It is not shown again: if you lose it, revoke it and make another.</p>
      <p>
        <input aria-label="Token secret" readOnly value={created.secret} size={48} onFocus={(e) => e.target.select()} />{" "}
        <button type="button" onClick={() => void copy()}>
          Copy
        </button>
      </p>
      <p className="muted">Try it:</p>
      <pre>{example}</pre>
      <button type="button" onClick={onDone}>
        Done
      </button>
    </section>
  );
}

function CreateToken({ ws, role, onCreated }: { ws: string; role: string; onCreated: (created: TokenCreated) => void }) {
  const grantable = useMemo(() => tokenScopes(role), [role]);
  const [name, setName] = useState("");
  const [days, setDays] = useState<number | null>(90);
  const [scopes, setScopes] = useState<Set<string>>(new Set());
  const [error, setError] = useState("");
  const create = useMutation({
    request: (body: { name: string; scopes: string[]; expiresInDays: number | null }) =>
      http.post<TokenCreated>(`/api/w/${ws}/tokens`, body),
    invalidates: ["tokens.list"],
  });

  function toggle(scope: string, on: boolean) {
    const next = new Set(scopes);
    if (on) next.add(scope);
    else next.delete(scope);
    setScopes(next);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      const created = await create.run({ name: name.trim(), scopes: [...scopes].sort(), expiresInDays: days });
      setName("");
      setScopes(new Set());
      onCreated(created);
    } catch (e) {
      setError(`Could not make the token: ${failure(e)}`);
    }
  }

  return (
    <form className="panel" aria-label="New API token" onSubmit={(event) => void submit(event)}>
      <h2>New token</h2>
      <p>
        <label>
          Token name{" "}
          <input aria-label="Token name" value={name} maxLength={80} onChange={(event) => setName(event.target.value)} />
        </label>{" "}
        <label>
          Expires{" "}
          <select
            aria-label="Expires"
            value={days === null ? "never" : String(days)}
            onChange={(event) => setDays(event.target.value === "never" ? null : Number(event.target.value))}
          >
            {EXPIRY.map((option) => (
              <option key={option.label} value={option.days === null ? "never" : String(option.days)}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
      </p>
      <fieldset aria-label="Scopes">
        <legend>Scopes: what the token may do, within what your role allows</legend>
        <p>
          <button type="button" onClick={() => setScopes(new Set(grantable.filter((s) => s.endsWith(".read"))))}>
            Read only
          </button>{" "}
          <button type="button" onClick={() => setScopes(new Set())}>
            Clear
          </button>
        </p>
        {byArea(grantable).map(([area, list]) => (
          <p key={area}>
            <span className="muted">{area}: </span>
            {list.map((scope) => (
              <label key={scope} style={{ marginRight: 12 }} title={SCOPE_HELP[scope] ?? scope}>
                <input type="checkbox" checked={scopes.has(scope)} onChange={(event) => toggle(scope, event.target.checked)} />{" "}
                {scope}
                {SCOPE_HELP[scope] && <span className="muted"> ({SCOPE_HELP[scope]})</span>}
              </label>
            ))}
          </p>
        ))}
      </fieldset>
      <p>
        <button type="submit" disabled={create.pending || !name.trim() || scopes.size === 0}>
          Create token
        </button>
      </p>
      {error && <p className="error">{error}</p>}
    </form>
  );
}

function TokenRequests({ ws, token }: { ws: string; token: ApiToken }) {
  const requests = useQuery(keys.tokenRequests(ws, token.id), () =>
    http.get<AccessEntry[]>(`/api/w/${ws}/tokens/${token.id}/requests?limit=20`),
  );
  if (requests.status === "error") return <p className="error">The requests could not be read.</p>;
  const list = requests.data ?? [];
  return (
    <ul aria-label={`Requests of ${token.name}`} className="activity">
      {list.map((entry) => (
        <li key={entry.id}>
          <time dateTime={entry.at}>{when(entry.at)}</time>
          <span>
            {entry.method} {entry.path}
          </span>
          <span className={entry.status >= 400 ? "error" : "muted"}>{entry.status}</span>
          {entry.userAgent && <span className="muted">{entry.userAgent}</span>}
        </li>
      ))}
      {requests.status !== "loading" && list.length === 0 && <li className="muted">No requests yet.</li>}
    </ul>
  );
}

function TokenTable({ ws, list, everyone, me, onRotated }: {
  ws: string;
  list: ApiToken[];
  everyone: boolean;
  me: Me;
  onRotated: (created: TokenCreated) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const revoke = useMutation({
    request: (token: ApiToken) => http.delete<ApiToken>(`/api/w/${ws}/tokens/${token.id}`),
    invalidates: ["tokens.list"],
  });
  const rotate = useMutation({
    request: (token: ApiToken) => http.post<TokenCreated>(`/api/w/${ws}/tokens/${token.id}/rotate`, {}),
    invalidates: ["tokens.list"],
  });

  async function rotateToken(token: ApiToken) {
    if (!window.confirm(`Replace "${token.name}" with a new token? The current one stops working at once.`)) return;
    try {
      onRotated(await rotate.run(token));
    } catch (error) {
      toast(`Could not rotate ${token.name}: ${failure(error)}`);
    }
  }
  const now = Date.now();

  async function revokeToken(token: ApiToken) {
    const whose = token.userId === me.id ? "your token" : `${token.ownerName}'s token`;
    if (!window.confirm(`Revoke ${whose} "${token.name}"? Anything using it stops working at once.`)) return;
    try {
      await revoke.run(token);
      toast(`Revoked ${token.name}`);
    } catch (error) {
      toast(`Could not revoke ${token.name}: ${failure(error)}`);
    }
  }

  return (
    <table aria-label="API tokens">
      <thead>
        <tr>
          <th>Name</th>
          <th>Token</th>
          {everyone && <th>Owner</th>}
          <th>Scopes</th>
          <th>Created</th>
          <th>Last used</th>
          <th>Expires</th>
          <th>Status</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {list.map((token) => {
          const active = status(token, now) === "Active";
          return (
            <Fragment key={token.id}>
              <tr>
                <td>{token.name}</td>
                <td>
                  <code>{token.prefix}…</code>
                </td>
                {everyone && <td>{token.ownerName}</td>}
                <td>{token.scopes.join(", ")}</td>
                <td>{when(token.createdAt)}</td>
                <td>{when(token.lastUsedAt)}</td>
                <td>{token.expiresAt ? when(token.expiresAt) : "never"}</td>
                <td>
                  {status(token, now)}
                  {unused(token, now) && <span className="muted"> (unused for {UNUSED_DAYS}+ days)</span>}
                </td>
                <td>
                  <button type="button" onClick={() => setOpen(open === token.id ? null : token.id)}>
                    {open === token.id ? "Hide requests" : `Requests of ${token.name}`}
                  </button>{" "}
                  {active && token.userId === me.id && (
                    <button type="button" disabled={rotate.pending} onClick={() => void rotateToken(token)}>
                      Rotate {token.name}
                    </button>
                  )}{" "}
                  {active && (
                    <button type="button" disabled={revoke.pending} onClick={() => void revokeToken(token)}>
                      Revoke {token.name}
                    </button>
                  )}
                </td>
              </tr>
              {open === token.id && (
                <tr>
                  <td colSpan={everyone ? 9 : 8}>
                    <TokenRequests ws={ws} token={token} />
                  </td>
                </tr>
              )}
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
}

const ACCESS_PAGE = 50;

/** The workspace's access log (permission access.read): who called commands and extension routes,
 * and every token request, newest first. */
function AccessLog({ ws }: { ws: string }) {
  const [auth, setAuth] = useState<"session" | "token" | null>(null);
  const [before, setBefore] = useState<string | null>(null);
  const entries = useQuery(keys.accessLog(ws, auth, before), () =>
    http.get<AccessEntry[]>(
      `/api/w/${ws}/access-log?limit=${ACCESS_PAGE}${auth ? `&auth=${auth}` : ""}${before ? `&before=${before}` : ""}`,
    ),
  );
  const list = entries.data ?? [];
  return (
    <section aria-label="Access log">
      <h2>Access log</h2>
      <p className="muted">Every request made with a token, and every command and extension request, newest first.</p>
      <p>
        <label>
          Requests{" "}
          <select
            aria-label="Authentication"
            value={auth ?? "all"}
            onChange={(event) => {
              setBefore(null);
              setAuth(event.target.value === "all" ? null : (event.target.value as "session" | "token"));
            }}
          >
            <option value="all">all</option>
            <option value="token">with a token</option>
            <option value="session">signed in</option>
          </select>
        </label>{" "}
        {before && (
          <button type="button" onClick={() => setBefore(null)}>
            Newest
          </button>
        )}
      </p>
      {entries.status === "error" && <p className="error">The access log could not be read.</p>}
      <ul aria-label="Access log entries" className="activity">
        {list.map((entry) => (
          <li key={entry.id}>
            <time dateTime={entry.at}>{when(entry.at)}</time>
            <span className="who">{entry.userName}</span>
            <span>
              {entry.method} {entry.path}
            </span>
            <span className={entry.status >= 400 ? "error" : "muted"}>{entry.status}</span>
            <span className="muted">
              {entry.auth === "token" ? `token ${entry.tokenName ?? "(deleted)"} ${entry.tokenPrefix ?? ""}` : "session"}
            </span>
          </li>
        ))}
        {entries.status === "ready" && list.length === 0 && <li className="muted">Nothing yet.</li>}
      </ul>
      {list.length === ACCESS_PAGE && (
        <button type="button" onClick={() => setBefore(list[list.length - 1].id)}>
          Older
        </button>
      )}
    </section>
  );
}

export function TokensPage({ ws, me }: { ws: string; me: Me }) {
  const membership = membershipOf(me, ws);
  const role = membership?.role ?? null;
  const manager = Boolean(role && can(role, "tokens.manage"));
  const [owner, setOwner] = useState<"mine" | "all">("mine");
  const [inactive, setInactive] = useState(false);
  const [created, setCreated] = useState<TokenCreated | null>(null);
  const everyone = manager && owner === "all";
  const tokens = useQuery(keys.tokensList(ws, everyone ? "all" : "mine", inactive), () =>
    http.get<ApiToken[]>(`/api/w/${ws}/tokens?owner=${everyone ? "all" : "mine"}${inactive ? "&inactive=true" : ""}`),
  );

  if (!role || !can(role, "tokens.use")) return <p className="muted">API tokens are not available to you here.</p>;
  const list = tokens.data ?? [];
  return (
    <section className="page">
      <h1>API tokens</h1>
      <p className="muted">
        A token lets the mobile app or an integration call the API as you, in this workspace only, with the scopes you
        give it. Send it as <code>Authorization: Bearer wdp_…</code>.
      </p>
      {created ? (
        <NewToken created={created} ws={ws} onDone={() => setCreated(null)} />
      ) : (
        <CreateToken ws={ws} role={role} onCreated={setCreated} />
      )}
      <h2>{everyone ? "Every token in this workspace" : "Your tokens"}</h2>
      {manager && (
        <div role="tablist" aria-label="Whose tokens">
          <button type="button" role="tab" aria-selected={!everyone} onClick={() => setOwner("mine")}>
            Yours
          </button>
          <button type="button" role="tab" aria-selected={everyone} onClick={() => setOwner("all")}>
            Everyone's
          </button>
        </div>
      )}
      <p>
        <label>
          <input type="checkbox" checked={inactive} onChange={(event) => setInactive(event.target.checked)} /> Show revoked
          and expired tokens
        </label>
      </p>
      {tokens.status === "error" && <p className="error">The tokens could not be read.</p>}
      {everyone && list.some((token) => unused(token, Date.now())) && (
        <p className="muted">
          {list.filter((token) => unused(token, Date.now())).length} live token(s) have not been used for {UNUSED_DAYS}{" "}
          days or more: revoke the ones nobody needs.
        </p>
      )}
      {list.length > 0 && <TokenTable ws={ws} list={list} everyone={everyone} me={me} onRotated={setCreated} />}
      {tokens.status === "ready" && list.length === 0 && <p className="muted">No tokens yet.</p>}
      {can(role, "access.read") && <AccessLog ws={ws} />}
    </section>
  );
}
