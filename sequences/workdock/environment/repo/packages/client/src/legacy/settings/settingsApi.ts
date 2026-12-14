// Settings of the settings page: /api/v1/settings?workspace=<slug>, values as text, cached here
// for the life of the page.
export interface LegacySettings {
  display_name?: string;
  "archive.block_open_tasks"?: string;
  default_task_view?: string;
  [key: string]: string | undefined;
}

const cache = new Map<string, LegacySettings>();
const pending = new Map<string, Promise<LegacySettings>>();

async function call(method: string, url: string, body?: unknown): Promise<{ settings: LegacySettings }> {
  const response = await fetch(url, {
    method,
    credentials: "same-origin",
    headers: body ? { "content-type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) throw new Error(`settings: ${response.status}`);
  return response.json();
}

export function cachedSettings(slug: string): LegacySettings | undefined {
  return cache.get(slug);
}

export function loadSettings(slug: string): Promise<LegacySettings> {
  const known = cache.get(slug);
  if (known) return Promise.resolve(known);
  let request = pending.get(slug);
  if (!request) {
    request = call("GET", `/api/v1/settings?workspace=${encodeURIComponent(slug)}`).then(({ settings }) => {
      cache.set(slug, settings);
      pending.delete(slug);
      return settings;
    });
    pending.set(slug, request);
  }
  return request;
}

export async function saveSettings(slug: string, settings: LegacySettings): Promise<LegacySettings> {
  const answer = await call("PUT", "/api/v1/settings", { workspace: slug, settings });
  cache.set(slug, answer.settings);
  return answer.settings;
}
