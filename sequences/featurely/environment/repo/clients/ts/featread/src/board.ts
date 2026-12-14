// The rows of dispatch's board web page: every zone with counters in the zone view and its standing
// orders today, read straight from the online store. The page shows what `bin/featctl run
// ops_board` shows (consumers/ops_board); it is declared in registry/consumers.yaml as
// `ops_board_web`.

import type { Reader } from "./reader.ts";

export const BOARD_REF = "zone_orders_today@1";
export const BOARD_VIEW = "zone_demand";

export interface BoardRow {
  zone: string;
  area: string; // z_<area>_<nn>
  orders: number;
  day: string; // the UTC day counted, yyyymmdd
}

export interface Board {
  day: string;
  rows: BoardRow[];
  areas: { area: string; zones: number; orders: number }[];
}

export function areaOf(zone: string): string {
  const m = /^z_([a-z]+)_[0-9]{2}$/.exec(zone);
  return m ? m[1] : "";
}

/** The board: zones sorted, orders per zone, totals per area. */
export async function board(reader: Reader, zones?: string[]): Promise<Board> {
  const ids = zones ?? (await reader.entities(BOARD_VIEW));
  const rows = await reader.get(ids, [BOARD_REF]);
  const out: BoardRow[] = ids
    .map((zone) => {
      const r = rows[zone][BOARD_REF];
      return { zone, area: areaOf(zone), orders: Number(r.value ?? 0), day: r.days[r.days.length - 1] ?? "" };
    })
    .sort((a, b) => (a.zone < b.zone ? -1 : a.zone > b.zone ? 1 : 0));
  const areas = new Map<string, { area: string; zones: number; orders: number }>();
  for (const row of out) {
    const a = areas.get(row.area) ?? { area: row.area, zones: 0, orders: 0 };
    a.zones += 1;
    a.orders += row.orders;
    areas.set(row.area, a);
  }
  return {
    day: out[0]?.day ?? "",
    rows: out,
    areas: [...areas.values()].sort((a, b) => (a.area < b.area ? -1 : a.area > b.area ? 1 : 0)),
  };
}
