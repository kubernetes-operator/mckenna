// Security advisories (roadmap phase 4).
export interface Affected { package: string; range: string | null; patched: string | null }
export interface AdvisoryRow {
  id?: string;
  issuer: string;
  advisory_id: string;
  product_slug: string | null;
  cves: string[];
  title: string;
  severity: string | null;
  cvss_score: number | null;
  cvss_vector: string | null;
  kev: boolean;
  kev_added: string | null;
  priority: "P0" | "P1" | "P2" | "P3" | "pending";
  status: string | null;
  affected: Affected[];
  published_at: string | null;
  withdrawn: boolean;
  source_url: string;
  verified_at: string | null;
  approval?: "approved" | "pending" | "unpublished";
  changed_since_approval?: boolean;
}

export const priorityLabel: Record<string, string> = {
  P0: "P0 실제 악용", P1: "P1 긴급", P2: "P2 높음", P3: "P3 보통", pending: "미확인",
};
export const severityLabel: Record<string, string> = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
export const priorityOptions: [string, string][] = [["", "전체 우선순위"], ["P0", "P0 실제 악용"], ["P1", "P1 긴급"], ["P2", "P2 높음"], ["P3", "P3 보통"], ["pending", "미확인"]];

export function affectedText(a: Affected[]): string {
  return a.map((x) => `${x.range ?? "?"}${x.patched ? ` → ${x.patched}` : ""}`).join(", ");
}

export function securityQuery(scope: "public" | "admin", f: { priority?: string; q?: string; state?: string }, csv = false): string {
  const p = new URLSearchParams();
  if (f.priority) p.append("priority", f.priority);
  if (f.q && f.q.trim()) p.set("q", f.q.trim().slice(0, 64));
  if (scope === "admin" && f.state && f.state !== "all") p.set("state", f.state);
  if (csv) p.set("format", "csv");
  const qs = p.toString();
  return `/api/v1/${scope}/security${qs ? `?${qs}` : ""}`;
}
