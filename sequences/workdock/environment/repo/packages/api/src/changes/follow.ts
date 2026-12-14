// What follows a recorded change. The activity log is the one place every change people can see
// passes through (ADR 0007): commands through the dispatcher, the routes that change data through
// their own record call. So the areas that react to changes follow the log rather than each writer:
// whatever is recorded is also indexed for search (ADR 0013) and told to the people it concerns
// (ADR 0012), in the same transaction, with the same actor and values.
//
// A follower that fails fails the change: the transaction is rolled back and nothing is recorded,
// indexed or told. Followers read and write through the repositories with the change's TenantCtx.
import type { ActivityRecord } from "@workdock/shared";
import type { TenantCtx } from "../db/tenant.js";
import { notifyChange } from "../notifications/notify.js";
import { indexChange } from "../search/documents.js";

export async function followChange(t: TenantCtx, change: ActivityRecord): Promise<void> {
  await indexChange(t, change);
  await notifyChange(t, change);
}
