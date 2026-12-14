// The bar under the top bar: the workspace's search box, the open project's watch switch, and the
// Inbox (docs/adr/0012-notifications.md, docs/adr/0013-search.md).
import type { Me } from "@workdock/shared";
import type { Route } from "../router";
import { InboxButton } from "./inbox/InboxButton";
import { WatchToggle } from "./inbox/WatchToggle";
import { SearchBox } from "./search/SearchBox";

export function HeaderTools({ ws, me, route }: { ws: string; me: Me; route: Route }) {
  return (
    <div className="toolbar">
      <SearchBox ws={ws} initial={route.name === "search" ? (route.query.get("q") ?? "") : ""} />
      <span className="spacer" />
      {route.name === "project" && route.key && <WatchToggle ws={ws} projectKey={route.key} />}
      <InboxButton ws={ws} me={me} />
    </div>
  );
}
