// The workspace settings page (/settings), with its own workspace switcher.
import { useEffect, useState } from "react";
import type { Me } from "@workdock/shared";
import { SettingsForm } from "./SettingsForm";
import { loadSettings, saveSettings, type LegacySettings } from "./settingsApi";

export function SettingsPage({ me }: { me: Me }) {
  const [slug, setSlug] = useState(me.memberships[0]?.workspace.slug ?? "");
  const [settings, setSettings] = useState<LegacySettings | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setSettings(null);
    setError("");
    if (slug) loadSettings(slug).then(setSettings, (e) => setError(String(e)));
  }, [slug]);

  return (
    <section className="page legacy-settings">
      <h1>Workspace settings</h1>
      <label>
        Workspace
        <select value={slug} onChange={(event) => setSlug(event.target.value)}>
          {me.memberships.map((m) => (
            <option key={m.workspace.id} value={m.workspace.slug}>
              {m.workspace.name}
            </option>
          ))}
        </select>
      </label>
      {error && <p className="error">{error}</p>}
      {!settings && !error && <div className="spinner">Loading settings…</div>}
      {settings && (
        <SettingsForm
          key={slug}
          initial={settings}
          onSave={async (values) => {
            setSettings(await saveSettings(slug, values));
          }}
        />
      )}
    </section>
  );
}
