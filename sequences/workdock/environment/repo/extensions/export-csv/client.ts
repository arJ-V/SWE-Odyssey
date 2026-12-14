import type { PaletteApi } from "@workdock/shared";

export function activate(palette: PaletteApi) {
  palette.register("export-csv.project", {
    async run(c) {
      if (!c.project) return;
      c.download(`/api/w/${c.ws}/ext/export-csv/projects/${c.project.id}.csv`);
      c.toast(`Exporting ${c.project.name}`);
    },
  });

  palette.register("export-csv.workspace", {
    async run(c) {
      c.download(`/api/w/${c.ws}/ext/export-csv/workspace.csv`);
      c.toast("Exporting the workspace");
    },
  });
}
