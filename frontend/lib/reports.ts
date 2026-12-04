// Report Studio / publications (roadmap phase 6).
export interface Row { cells: string[]; source_url: string | null; include: boolean }
/** 회사 이미지 attached to a block (bytes are content-addressed by sha256; title/credit copied at attach time). */
export interface BlockImage { sha256: string; title: string; credit: string; width: number; height: number; size: "s" | "m" | "l"; caption?: string }
export interface CompanyImage { sha256: string; title: string; credit: string; width: number; height: number; mime: string; size_bytes: number; uploaded_by: string; created_at: string | null }
/** Same caps as the server renderer (reports/images.py SIZES / MAX_H). */
export const IMAGE_SIZES: Record<BlockImage["size"], { label: string; maxW: number; maxH: number }> = {
  s: { label: "작게", maxW: 40, maxH: 90 }, m: { label: "중간", maxW: 70, maxH: 150 }, l: { label: "크게", maxW: 100, maxH: 220 },
};
export interface Block {
  key: string; type: "topic" | "table" | "text" | "foot"; heading?: string;
  title?: string; summary?: string; badge?: string; text?: string; note?: string; columns?: string[]; rows?: Row[];
  link_label?: string; image?: BlockImage; limit?: number | null; auto?: boolean;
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
      const e: Record<string, unknown> = { key: b.key, image: b.image ? { sha256: b.image.sha256, size: b.image.size, caption: b.image.caption ?? "" } : null };
      if (b.type === "topic") { e.title = b.title ?? ""; e.summary = b.summary ?? ""; }
      if (b.type === "text") e.text = b.text ?? "";
      if (b.type === "table") { e.note = b.note ?? ""; e.include = (b.rows ?? []).map((r) => r.include); e.limit = typeof b.limit === "number" ? b.limit : null; }
      return e;
    }),
  };
}

/** Same wording as the server renderer (reports/studio.py EMPTY_TEXT). */
export function emptyText(m: Manifest, b: Block): string {
  return m.kind === "weekly" && (b.key === "platform" || b.key === "components") ? "금주에 발표된 버전 정보는 없습니다." : "해당 기간에 승인된 항목이 없습니다.";
}

/** Rows printed for a table block (included rows, cut at the 표시 개수) and how many were left out. */
export function visibleRows(b: Block): { rows: Row[]; hidden: number } {
  const inc = (b.rows ?? []).filter((r) => r.include);
  if (typeof b.limit === "number" && b.limit >= 0 && b.limit < inc.length) return { rows: inc.slice(0, b.limit), hidden: inc.length - b.limit };
  return { rows: inc, hidden: 0 };
}

export function moveBlock(m: Manifest, key: string, dir: -1 | 1): Manifest {
  const bs = [...m.blocks];
  const i = bs.findIndex((b) => b.key === key);
  const j = i + dir;
  if (i < 0 || j < 0 || j >= bs.length - 1 || bs[i].type === "foot") return m;  // foot stays last
  [bs[i], bs[j]] = [bs[j], bs[i]];
  return { ...m, blocks: bs };
}
