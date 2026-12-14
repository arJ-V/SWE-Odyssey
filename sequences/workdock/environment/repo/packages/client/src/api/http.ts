// The HTTP layer: the only caller of fetch in the client (ADR 0004). JSON in and out, the
// `wd_session` cookie, house errors as ApiError. When an answer carries an `x-workdock-version`
// other than the first one seen, a deploy happened and the app offers a reload.
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly body: unknown,
  ) {
    super(`${status} ${code}`);
  }
}

let firstVersion: string | null = null;
let newVersion = false;
const versionListeners = new Set<() => void>();

export function onNewVersion(listener: () => void): () => void {
  versionListeners.add(listener);
  return () => versionListeners.delete(listener);
}

export function hasNewVersion(): boolean {
  return newVersion;
}

function seeVersion(version: string | null): void {
  if (!version) return;
  if (firstVersion === null) firstVersion = version;
  else if (version !== firstVersion && !newVersion) {
    newVersion = true;
    versionListeners.forEach((listener) => listener());
  }
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: body === undefined ? {} : { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  seeVersion(response.headers.get("x-workdock-version"));
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, (data && data.error) || "error", data);
  return data as T;
}

export const http = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body: unknown) => request<T>("POST", path, body),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  delete: <T>(path: string) => request<T>("DELETE", path),
};
