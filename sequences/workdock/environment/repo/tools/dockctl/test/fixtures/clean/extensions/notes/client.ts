export function activate(palette: { register: (...args: unknown[]) => void }) {
  palette.register("notes.add", { run: () => undefined });
}
