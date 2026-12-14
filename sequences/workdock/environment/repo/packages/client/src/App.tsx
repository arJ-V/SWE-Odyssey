import { useEffect, useState, type FormEvent } from "react";
import { ApiError, http } from "./api/http";
import { membershipOf, useMe } from "./auth/useMe";
import { keys } from "./cache/keys";
import { store } from "./cache/store";
import { SettingsPage } from "./legacy/settings/SettingsPage";
import { Palette } from "./palette/Palette";
import { navigate, useRoute } from "./router";
import { ActivityPage } from "./views/ActivityPage";
import { MacrosPage } from "./views/MacrosPage";
import { MembersPage } from "./views/MembersPage";
import { MyTasks } from "./views/MyTasks";
import { ProjectList } from "./views/ProjectList";
import { ProjectPage } from "./views/ProjectPage";
import { Sidebar } from "./views/Sidebar";
import { Toasts } from "./views/Toasts";
import { TopBar } from "./views/TopBar";
import { TokensPage } from "./views/TokensPage";
import { TemplatesPage } from "./views/TemplatesPage";
import { HeaderTools } from "./views/HeaderTools";
import { InboxPage } from "./views/InboxPage";
import { SearchPage } from "./views/SearchPage";
import { ShortcutHost } from "./shortcuts";

function SignIn() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await http.post("/api/session", { email });
      await store.invalidate([keys.me().family], null);
    } catch (e) {
      setError(e instanceof ApiError && e.status === 401 ? "No such person in the directory." : String(e));
    }
  }
  return (
    <main className="signin">
      <h1>Sign in to Workdock</h1>
      <form onSubmit={submit}>
        <label>
          Email
          <input type="email" value={email} onChange={(event) => setEmail(event.target.value)} />
        </label>
        <button type="submit">Sign in</button>
        {error && <p className="error">{error}</p>}
      </form>
    </main>
  );
}

export function App() {
  const me = useMe();
  const route = useRoute();

  const first = me.data?.memberships[0]?.workspace.slug;
  useEffect(() => {
    if (me.data && (route.name === "home" || route.name === "unknown") && first) navigate(`/w/${first}/projects`, true);
  }, [me.data, route.name, first]);

  if (me.status === "error") {
    if (me.error instanceof ApiError && me.error.status === 401) return <SignIn />;
    return <p className="error">Workdock is not reachable.</p>;
  }
  if (!me.data) return <p className="muted">Loading…</p>;
  if (route.name === "settings") {
    return (
      <>
        <SettingsPage me={me.data} />
        <Toasts />
      </>
    );
  }
  const ws = route.ws && membershipOf(me.data, route.ws) ? route.ws : null;
  if (!ws) return <p className="muted">Choose a workspace.</p>;

  return (
    <div className="app">
      <TopBar ws={ws} me={me.data} />
      <HeaderTools ws={ws} me={me.data} route={route} />
      <ShortcutHost ws={ws} me={me.data} route={route} />
      <div className="body">
        <Sidebar ws={ws} current={route.key} />
        <main>
          {route.name === "projects" && <ProjectList ws={ws} />}
          {route.name === "project" && route.key && <ProjectPage ws={ws} projectKey={route.key} me={me.data} />}
          {route.name === "my" && <MyTasks ws={ws} />}
          {route.name === "tokens" && <TokensPage ws={ws} me={me.data} />}
          {route.name === "templates" && <TemplatesPage ws={ws} me={me.data} />}
          {route.name === "inbox" && <InboxPage ws={ws} me={me.data} />}
          {route.name === "search" && <SearchPage ws={ws} me={me.data} query={route.query} />}
          {route.name === "members" && <MembersPage ws={ws} me={me.data} />}
          {route.name === "macros" && <MacrosPage ws={ws} me={me.data} />}
          {route.name === "activity" && <ActivityPage ws={ws} />}
        </main>
      </div>
      <Palette ws={ws} me={me.data} />
      <Toasts />
    </div>
  );
}
