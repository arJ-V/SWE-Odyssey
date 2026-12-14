import { Type } from "@sinclair/typebox";
import { NoteSchema } from "../../../shared/src/schemas/note.js";
import * as notes from "../repos/notes.js";

declare const app: { get: (...args: unknown[]) => void };

app.get(
  "/api/w/:ws/notes",
  { config: { permission: "notes.read" }, schema: { response: { 200: Type.Array(NoteSchema) } } },
  async () => notes.list({ workspaceId: "", userId: "", db: { query: async () => ({ rows: [] }) } }),
);

app.get("/api/health", { config: { public: true } }, async () => ({ ok: true }));
