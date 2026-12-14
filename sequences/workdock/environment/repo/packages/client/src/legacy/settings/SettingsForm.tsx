import { useState, type FormEvent } from "react";
import type { LegacySettings } from "./settingsApi";

export function SettingsForm({ initial, onSave }: { initial: LegacySettings; onSave: (s: LegacySettings) => Promise<void> }) {
  const [displayName, setDisplayName] = useState(initial.display_name ?? "");
  const [block, setBlock] = useState(["true", "on"].includes(initial["archive.block_open_tasks"] ?? ""));
  const [view, setView] = useState(initial.default_task_view ?? "list");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    try {
      await onSave({
        display_name: displayName,
        "archive.block_open_tasks": block ? "true" : "false",
        default_task_view: view,
      });
      setMessage("Saved. Reload the app to see the changes everywhere.");
    } catch (error) {
      setMessage(String(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} className="legacy-form">
      <label>
        Display name
        <input value={displayName} onChange={(event) => setDisplayName(event.target.value)} />
      </label>
      <label>
        <input type="checkbox" checked={block} onChange={(event) => setBlock(event.target.checked)} />
        Block archiving projects with open tasks
      </label>
      <label>
        Default task view
        <select value={view} onChange={(event) => setView(event.target.value)}>
          <option value="list">List</option>
          <option value="board">Board</option>
        </select>
      </label>
      <button type="submit" disabled={saving}>
        {saving ? "Saving…" : "Save settings"}
      </button>
      {message && <p>{message}</p>}
    </form>
  );
}
