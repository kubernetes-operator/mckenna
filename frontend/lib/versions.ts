// Version tracking (Phase 2): rows per product from official GitHub releases.
export interface VersionRow {
  id?: string;
  version: string;
  minor: string | null;
  channel: string;
  kind: "latest" | "minor" | "prerelease";
  released_at: string | null;
  source_url: string | null;
  verified_at: string | null;
  approval?: "approved" | "pending" | "unpublished";
  eos_end_date?: string | null;
  support?: "supported" | "ended" | null;
}

export interface VersionProduct { product: string; product_slug: string; repo: string; total?: number; rows: VersionRow[] }

export const kindLabel: Record<string, string> = { latest: "최신 안정판", minor: "minor 최신 패치", prerelease: "사전 릴리스" };
export const supportLabel: Record<string, string> = { supported: "지원 중", ended: "지원 종료" };

/** Products with a stable release published within `days` of `now` (metric card). */
export function recentReleases(items: VersionProduct[], days = 7, now: Date = new Date()): number {
  const since = now.getTime() - days * 86400000;
  return items.reduce((n, it) => n + it.rows.filter((r) => r.channel === "stable" && r.released_at && Date.parse(r.released_at) >= since).length, 0);
}
