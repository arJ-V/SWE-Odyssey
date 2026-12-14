import { NoteAddArgs, NoteSchema } from "@workdock/shared";

export function register(ext: { command: (...args: unknown[]) => void }) {
  ext.command("notes.add", { args: NoteAddArgs, result: NoteSchema }, async () => ({ type: "note", id: "n", text: "" }));
}
