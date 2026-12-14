// What a person hears about in a workspace: the daily digest email (on or off), the kinds they want
// (a kind that is not ticked is never written for them), and the projects they watch. Kinds that
// come from an extension that is switched off here are not offered.
import { useState } from "react";
import {
  NOTIFICATION_KIND_EXTENSION,
  NOTIFICATION_KIND_LABELS,
  NOTIFICATION_KINDS,
  type Me,
  type NotificationKind,
  type NotificationPreferencesChange,
} from "@workdock/shared";
import { extensionOn } from "../../extensions/enabled";
import { Link } from "../../router";
import { toast } from "../Toasts";
import { fullTime } from "./time";
import { usePreferences, useSavePreferences, useSetWatch, useWatching } from "./inboxApi";

export function offeredKinds(me: Me | undefined, ws: string): NotificationKind[] {
  return NOTIFICATION_KINDS.filter((kind) => {
    const owner = NOTIFICATION_KIND_EXTENSION[kind];
    return !owner || extensionOn(me, ws, owner);
  });
}

function Watched({ ws }: { ws: string }) {
  const watching = useWatching(ws);
  const setWatch = useSetWatch(ws);
  const list = (watching.data ?? []).filter((w) => w && w.watching);
  return (
    <section aria-labelledby="watched-heading" className="watched">
      <h3 id="watched-heading">Projects you watch</h3>
      {watching.status === "ready" && list.length === 0 && (
        <p className="muted">None. Open a project and press “Watch project” to hear when it is archived or restored.</p>
      )}
      <ul aria-label="Watched projects">
        {list.map((w) => (
          <li key={w.id}>
            <Link to={`/w/${ws}/p/${encodeURIComponent(w.projectKey)}`}>{w.projectName}</Link>{" "}
            <span className="key">{w.projectKey}</span>
            <span className="muted">{w.watchers === 1 ? " · only you" : ` · ${w.watchers} watching`}</span>{" "}
            <button
              type="button"
              aria-label={`Stop watching ${w.projectName}`}
              disabled={setWatch.pending}
              onClick={() => void setWatch.run({ projectId: w.id, watch: false })}
            >
              Stop watching
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function InboxSettings({ ws, me }: { ws: string; me: Me }) {
  const preferences = usePreferences(ws);
  const save = useSavePreferences(ws);
  const kinds = offeredKinds(me, ws);
  // A choice shows at once; the saved answer replaces it (or the old value comes back on a failure).
  const [chosen, setChosen] = useState<NotificationPreferencesChange>({});
  const p = preferences.data ? { ...preferences.data, ...chosen } : undefined;

  async function change(next: NotificationPreferencesChange, message: string) {
    setChosen(next);
    try {
      await save.run(next);
      toast(message);
    } catch {
      toast("Could not save your Inbox settings");
    } finally {
      setChosen({});
    }
  }

  return (
    <section aria-labelledby="inbox-settings-heading" className="inbox-settings">
      <h2 id="inbox-settings-heading">Settings</h2>
      {preferences.status === "error" && <p className="error">Your settings could not be loaded.</p>}
      {p && (
        <>
          <fieldset>
            <legend>Email</legend>
            <label>
              <input
                type="radio"
                name="digest"
                checked={p.digest === "daily"}
                disabled={save.pending}
                onChange={() => void change({ digest: "daily" }, "You will get a daily digest")}
              />{" "}
              Daily digest of what I have not read
            </label>
            <label>
              <input
                type="radio"
                name="digest"
                checked={p.digest === "off"}
                disabled={save.pending}
                onChange={() => void change({ digest: "off" }, "No more digest emails")}
              />{" "}
              No email
            </label>
            {p.lastDigestAt && <p className="muted">Last digest: {fullTime(p.lastDigestAt)}</p>}
          </fieldset>
          <fieldset>
            <legend>Tell me about</legend>
            {kinds.map((kind) => {
              const on = !p.muted.includes(kind);
              return (
                <label key={kind}>
                  <input
                    type="checkbox"
                    checked={on}
                    disabled={save.pending}
                    onChange={() => {
                      const muted = on ? [...p.muted, kind] : p.muted.filter((k) => k !== kind);
                      void change({ muted }, on ? `No more: ${NOTIFICATION_KIND_LABELS[kind].toLowerCase()}` : `Back on: ${NOTIFICATION_KIND_LABELS[kind].toLowerCase()}`);
                    }}
                  />{" "}
                  {NOTIFICATION_KIND_LABELS[kind]}
                </label>
              );
            })}
          </fieldset>
        </>
      )}
      <Watched ws={ws} />
    </section>
  );
}
