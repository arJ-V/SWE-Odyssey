import type { Me } from "@workdock/shared";
import { http } from "../api/http";
import { keys } from "../cache/keys";
import { useQuery } from "../cache/useQuery";

/** The signed-in person and their access (GET /api/me), fetched once at start and after sign-in. */
export function useMe() {
  return useQuery(keys.me(), () => http.get<Me>("/api/me"));
}

/** The person's membership of a workspace, from `me`. */
export function membershipOf(me: Me | undefined, ws: string | null) {
  return me?.memberships.find((membership) => membership.workspace.slug === ws) ?? null;
}
