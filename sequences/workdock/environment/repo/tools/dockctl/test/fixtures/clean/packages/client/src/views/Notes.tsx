import { keys } from "../cache/keys";

declare function useQuery(key: unknown): unknown;
declare function useMutation(options: { invalidates: string[] }): unknown;

export function Notes({ ws }: { ws: string }) {
  const notes = useQuery(keys.notes(ws));
  const add = useMutation({ invalidates: ["notes.list"] });
  return [notes, add];
}
