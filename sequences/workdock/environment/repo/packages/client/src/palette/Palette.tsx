// The command palette: Ctrl+K (or Cmd+K) opens a dialog named "Command palette" whose options are
// the commands available here, named by their titles (convention C5).
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import type { Me, RunContext } from "@workdock/shared";
import { ApiError, http } from "../api/http";
import type { Family } from "../cache/keys";
import { openSearch, SearchOptions } from "./SearchOptions";
import { store } from "../cache/store";
import { navigate } from "../router";
import { toast } from "../views/Toasts";
import { paletteContext } from "./context";
import { availableCommands, type PaletteCommand } from "./registry";
import { evaluate } from "./when";

type Step =
  | { kind: "list" }
  | { kind: "prompt"; label: string; initial: string; resolve: (value: string | null) => void }
  | { kind: "choose"; label: string; options: string[]; resolve: (value: number | null) => void };

export function Palette({ ws, me }: { ws: string; me: Me }) {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const [step, setStep] = useState<Step>({ kind: "list" });
  const [value, setValue] = useState("");
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen((was) => !was);
        setFilter("");
        setStep({ kind: "list" });
      } else if (event.key === "Escape") {
        setOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (open) input.current?.focus();
  }, [open, step]);

  const commands = useMemo(() => {
    if (!open) return [];
    const { values } = paletteContext();
    const needle = filter.trim().toLowerCase();
    return availableCommands(ws, me).filter(
      (command) => evaluate(command.when, values) && (!needle || command.title.toLowerCase().includes(needle)),
    );
  }, [open, filter, ws, me]);

  if (!open) return null;

  async function runCommand(command: PaletteCommand) {
    const { project } = paletteContext();
    const c: RunContext = {
      ws,
      project,
      async server(args) {
        const result = await http.post(`/api/w/${ws}/cmd/${command.id}`, { args });
        store.ingest(result);
        await store.invalidate(command.invalidates as Family[], ws);
        return result;
      },
      get: (path) => http.get(path),
      prompt: (label, initial = "") =>
        new Promise((resolve) => {
          setValue(initial);
          setStep({ kind: "prompt", label, initial, resolve });
        }),
      choose: (label, options) =>
        new Promise((resolve) => {
          setStep({ kind: "choose", label, options, resolve });
        }),
      toast,
      navigate,
      download(path) {
        const link = document.createElement("a");
        link.href = path;
        link.download = "";
        document.body.appendChild(link);
        link.click();
        link.remove();
      },
    };
    try {
      await command.run(c);
    } catch (error) {
      toast(`Could not ${command.title.toLowerCase()}: ${error instanceof ApiError ? error.code : String(error)}`);
    } finally {
      setOpen(false);
      setStep({ kind: "list" });
    }
  }

  function submitPrompt(event: FormEvent) {
    event.preventDefault();
    if (step.kind === "prompt") step.resolve(value);
  }

  return (
    <div className="palette-backdrop" onClick={() => setOpen(false)}>
      <div role="dialog" aria-label="Command palette" aria-modal="true" className="palette" onClick={(e) => e.stopPropagation()}>
        {step.kind === "list" && (
          <>
            <input
              ref={input}
              aria-label="Command"
              placeholder="Type a command"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && commands[0]) void runCommand(commands[0]);
                else if (event.key === "Enter" && openSearch(ws, filter)) setOpen(false);
              }}
            />
            <ul role="listbox" aria-label="Commands">
              {commands.map((command) => (
                <li key={command.id} role="option" aria-selected="false" onClick={() => void runCommand(command)}>
                  {command.title}
                </li>
              ))}
              {commands.length === 0 && <li className="muted">No commands</li>}
            </ul>
            <SearchOptions ws={ws} text={filter} onDone={() => setOpen(false)} />
          </>
        )}
        {step.kind === "prompt" && (
          <form onSubmit={submitPrompt}>
            <label>
              {step.label}
              <input ref={input} value={value} onChange={(event) => setValue(event.target.value)} />
            </label>
            <button type="submit">OK</button>
            <button type="button" onClick={() => step.resolve(null)}>Cancel</button>
          </form>
        )}
        {step.kind === "choose" && (
          <>
            <p>{step.label}</p>
            <ul role="listbox" aria-label={step.label}>
              {step.options.map((option, index) => (
                <li key={index} role="option" aria-selected="false" onClick={() => step.resolve(index)}>
                  {option}
                </li>
              ))}
            </ul>
            <button type="button" onClick={() => step.resolve(null)}>Cancel</button>
          </>
        )}
      </div>
    </div>
  );
}
