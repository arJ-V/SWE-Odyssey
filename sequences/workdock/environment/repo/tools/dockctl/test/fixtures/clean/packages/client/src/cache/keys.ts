export const FAMILIES = ["notes.list"] as const;

export const keys = {
  notes: (ws: string) => ({ family: "notes.list", ws, params: [] }),
};
