// Report Studio / publications (roadmap phase 6).
export interface Row { cells: string[]; source_url: string | null; include: boolean }
export interface Block {
  key: string; type: "topic" | "table" | "text" | "foot"; heading?: string;
  title?: string; summary?: string; badge?: string; text?: string; note?: string; columns?: string[]; rows?: Row[];
  link_label?: string;
}
export interface Manifest { kind: "weekly" | "security"; issue_label: string; title: string; period?: [string, string]; generated_at?: string; blocks: Block[] }
export interface Revision { revision_no: number; status: string; author: string; note: string | null; created_at: string | null; approved_by: string | null }
export interface PubInfo { id?: string; slug: string; kind: string; title: string; issue_label: string; period?: [string, string] | null;
  revision_no: number; published_at: string; withdrawn: boolean; pdf: boolean; pdf_pages: number | null; published_by?: string }
export interface ReportView { id: string; kind: string; issue_key: string; revision_no: number; status: string; manifest: Manifest;
  problems: { blocking: string[]; warnings: string[] }; revisions: Revision[]; publications: PubInfo[] }

export const statusLabel: Record<string, string> = { draft: "초안", approved: "승인됨", published: "발행됨" };
export const SUMMARY_MIN = 90;
export const SUMMARY_MAX = 110;

/** Edits payload for PATCH /draft: only editable wording, row selection and order (facts are locked server-side). */
export function editsFrom(m: Manifest): Record<string, unknown> {
  return {
    title: m.title,
    order: m.blocks.map((b) => b.key),
    blocks: m.blocks.filter((b) => b.type !== "foot").map((b) => {
      const e: Record<string, unknown> = { key: b.key };
      if (b.type === "topic") { e.title = b.title ?? ""; e.summary = b.summary ?? ""; }
      if (b.type === "text") e.text = b.text ?? "";
      if (b.type === "table") { e.note = b.note ?? ""; e.include = (b.rows ?? []).map((r) => r.include); }
      return e;
    }),
  };
}

export function moveBlock(m: Manifest, key: string, dir: -1 | 1): Manifest {
  const bs = [...m.blocks];
  const i = bs.findIndex((b) => b.key === key);
  const j = i + dir;
  if (i < 0 || j < 0 || j >= bs.length - 1 || bs[i].type === "foot") return m;  // foot stays last
  [bs[i], bs[j]] = [bs[j], bs[i]];
  return { ...m, blocks: bs };
}
