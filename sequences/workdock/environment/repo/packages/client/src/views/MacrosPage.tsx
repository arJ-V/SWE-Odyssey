import type { Macro, Me } from "@workdock/shared";
import { ApiError, http } from "../api/http";
import { keys } from "../cache/keys";
import { useMutation } from "../cache/useMutation";
import { useQuery } from "../cache/useQuery";
import { toast } from "./Toasts";

export function MacrosPage({ ws, me }: { ws: string; me: Me }) {
  const macros = useQuery(keys.macrosList(ws), () => http.get<Macro[]>(`/api/w/${ws}/ext/macros/`));
  const run = useMutation({
    request: (macro: Macro) => http.post(`/api/w/${ws}/cmd/macros.run`, { args: { macroId: macro.id } }),
    invalidates: ["projects.list", "projects.detail", "tasks.byProject", "tasks.mine", "labels.list"],
  });

  async function runMacro(macro: Macro) {
    try {
      await run.run(macro);
      toast(`Ran ${macro.name}`);
    } catch (error) {
      toast(`Could not run ${macro.name}: ${error instanceof ApiError ? error.code : String(error)}`);
    }
  }

  if (macros.status === "error") return <p className="muted">Macros are not available here.</p>;
  return (
    <section className="page">
      <h1>Macros</h1>
      <p className="muted">Save new macros with "Save macro" in the command palette (Ctrl+K).</p>
      <ul aria-label="Macros">
        {(macros.data ?? []).map((macro) => (
          <li key={macro.id}>
            <span className="title">{macro.name}</span>
            <span className="muted">
              {" "}
              {macro.steps.length} step(s){macro.shared ? (macro.userId === me.id ? ", shared by you" : ", shared") : ""}
            </span>{" "}
            <button type="button" disabled={run.pending} onClick={() => void runMacro(macro)}>
              Run {macro.name}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
