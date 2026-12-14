import { useEffect, useState, useSyncExternalStore } from "react";
import { can, type Me } from "@workdock/shared";
import { hasNewVersion, http, onNewVersion } from "../api/http";
import { membershipOf } from "../auth/useMe";
import { store } from "../cache/store";
import { cachedSettings, loadSettings } from "../legacy/settings/settingsApi";
import { Link, navigate } from "../router";

function useDisplayName(ws: string, fallback: string): string {
  const [name, setName] = useState(cachedSettings(ws)?.display_name || fallback);
  useEffect(() => {
    let live = true;
    setName(cachedSettings(ws)?.display_name || fallback);
    loadSettings(ws).then(
      (settings) => live && setName(settings.display_name || fallback),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [ws, fallback]);
  return name;
}

export function TopBar({ ws, me }: { ws: string; me: Me }) {
  const membership = membershipOf(me, ws);
  const name = useDisplayName(ws, membership?.workspace.name ?? ws);
  const newVersion = useSyncExternalStore(onNewVersion, hasNewVersion);

  async function signOut() {
    await http.delete("/api/session");
    store.clear();
    navigate("/", true);
    window.location.reload();
  }

  return (
    <header className="topbar">
      <span className="workspace-name" aria-label="Workspace name">
        {name}
      </span>
      <select
        aria-label="Switch workspace"
        value={ws}
        onChange={(event) => navigate(`/w/${event.target.value}/projects`)}
      >
        {me.memberships.map((m) => (
          <option key={m.workspace.id} value={m.workspace.slug}>
            {m.workspace.name}
          </option>
        ))}
      </select>
      <nav aria-label="Main">
        <Link to={`/w/${ws}/projects`}>Projects</Link>
        <Link to={`/w/${ws}/my`}>My tasks</Link>
        {membership?.extensions.includes("templates") && <Link to={`/w/${ws}/templates`}>Templates</Link>}
        <Link to={`/w/${ws}/members`}>Members</Link>
        <Link to={`/w/${ws}/macros`}>Macros</Link>
        {membership && can(membership.role, "activity.read") && <Link to={`/w/${ws}/activity`}>Activity</Link>}
        {membership && can(membership.role, "settings.manage") && <Link to="/settings">Settings</Link>}
      </nav>
      <span className="spacer" />
      {newVersion && (
        <button type="button" onClick={() => window.location.reload()}>
          New version: reload
        </button>
      )}
      <Link to={`/w/${ws}/tokens`}>API tokens</Link>
      <span className="who">{me.displayName}</span>
      <button type="button" onClick={() => void signOut()}>
        Sign out
      </button>
    </header>
  );
}
