import { Type, type Static } from "@sinclair/typebox";
import { ROLES } from "../roles.js";
import { Uuid } from "./common.js";
import { WorkspaceSchema } from "./workspace.js";

export const RoleSchema = Type.Union(ROLES.map((role) => Type.Literal(role)));

/** A person's membership of one workspace. */
export const MembershipSchema = Type.Object({
  type: Type.Literal("membership"),
  id: Uuid,
  userId: Uuid,
  email: Type.String(),
  displayName: Type.String(),
  role: RoleSchema,
});

export const RoleChangeBody = Type.Object({ role: RoleSchema }, { additionalProperties: false });

/** The signed-in person (GET /api/me), with their access in every workspace. */
export const MeSchema = Type.Object({
  type: Type.Literal("me"),
  id: Uuid,
  email: Type.String(),
  displayName: Type.String(),
  memberships: Type.Array(
    Type.Object({
      workspace: WorkspaceSchema,
      role: RoleSchema,
      extensions: Type.Array(Type.String()),
    }),
  ),
});

export const SignInBody = Type.Object({ email: Type.String({ minLength: 3 }) }, { additionalProperties: false });

export type Membership = Static<typeof MembershipSchema>;
export type Me = Static<typeof MeSchema>;
