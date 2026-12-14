// The app's routes (a small history router).
//   /w/:ws/projects   /w/:ws/p/:key   /w/:ws/my   /w/:ws/members   /w/:ws/macros   /w/:ws/activity
//   /settings
import { useSyncExternalStore, type AnchorHTMLAttributes, type MouseEvent } from "react";

export interface Route {
  name: "projects" | "project" | "my" | "members" | "macros" | "activity" | "settings" | "tokens" | "templates" | "inbox" | "search" | "home" | "unknown";
  ws: string | null;
  key?: string;
  query: URLSearchParams;
}

const listeners = new Set<() => void>();
window.addEventListener("popstate", () => listeners.forEach((listener) => listener()));

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

let cached: { href: string; route: Route } | null = null;

export function parse(pathname: string, search: string): Route {
  const query = new URLSearchParams(search);
  const parts = pathname.split("/").filter(Boolean).map(decodeURIComponent);
  if (parts.length === 0) return { name: "home", ws: null, query };
  if (parts[0] === "settings" && parts.length === 1) return { name: "settings", ws: null, query };
  if (parts[0] === "w" && parts[1]) {
    const ws = parts[1];
    if (parts[2] === "projects" && parts.length === 3) return { name: "projects", ws, query };
    if (parts[2] === "p" && parts[3] && parts.length === 4) return { name: "project", ws, key: parts[3], query };
    if (parts[2] === "my") return { name: "my", ws, query };
    if (parts[2] === "tokens") return { name: "tokens", ws, query };
    if (parts[2] === "templates") return { name: "templates", ws, query };
    if (parts[2] === "inbox") return { name: "inbox", ws, query };
    if (parts[2] === "search") return { name: "search", ws, query };
    if (parts[2] === "members") return { name: "members", ws, query };
    if (parts[2] === "macros") return { name: "macros", ws, query };
    if (parts[2] === "activity") return { name: "activity", ws, query };
    if (parts.length === 2) return { name: "projects", ws, query };
  }
  return { name: "unknown", ws: null, query };
}

function current(): Route {
  const href = window.location.pathname + window.location.search;
  if (!cached || cached.href !== href) cached = { href, route: parse(window.location.pathname, window.location.search) };
  return cached.route;
}

export function useRoute(): Route {
  return useSyncExternalStore(subscribe, current);
}

export function navigate(path: string, replace = false): void {
  if (replace) window.history.replaceState(null, "", path);
  else window.history.pushState(null, "", path);
  listeners.forEach((listener) => listener());
}

export function Link({ to, onClick, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { to: string }) {
  return (
    <a
      href={to}
      {...rest}
      onClick={(event: MouseEvent<HTMLAnchorElement>) => {
        onClick?.(event);
        if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey) return;
        event.preventDefault();
        navigate(to);
      }}
    />
  );
}
