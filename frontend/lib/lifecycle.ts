// Lifecycle search helpers. Filter options/labels mirror mockup v0.3; date-range filter is the
// "사용자 지정 EOS 기간 필터" required by docs/05 + docs/08. CSV uses the identical query string.
export type LifeStatus = "all" | "active" | "expired" | "unknown";

export const statusOptions: [LifeStatus, string][] = [
  ["all", "전체 (최근 5년 종료 포함)"],
  ["active", "지원 중 / 예정"],
  ["expired", "최근 5년 지원 종료"],
  ["unknown", "미확인"],
];

export const phaseLabels: Record<string, string> = {
  general: "일반 지원", security: "보안 지원", extended: "연장 지원", eol: "EOL", eos: "EOS",
};

export const rowStatusLabel: Record<string, string> = { expired: "지원 종료", supported: "지원 중", unknown: "미확인" };
export const provenanceLabel: Record<string, string> = { official: "공식", calculated: "정책 계산", unknown: "미확인" };
export const dateKindLabel: Record<string, string> = { actual: "실제", planned: "예정", observed: "관측", unknown: "—" };

export interface LifeFilter {
  status: LifeStatus;
  endFrom?: string;
  endTo?: string;
  products?: string[];
  phases?: string[];
  q?: string;
}

export interface LifeRow {
  product: string;
  product_slug: string;
  branch: string;
  phase: string;
  edition: string | null;
  distribution: string | null;
  end_date: string | null;
  precision?: string;
  status: string;
  date_kind: string;
  provenance: string;
  support_conditions: string | null;
  calculation_basis: string | null;
  source_url: string | null;
  verified_at: string | null;
  entry_method?: string;
  // admin view only (GET /api/v1/admin/lifecycle)
  id?: string;
  approval?: "approved" | "pending" | "unpublished";
  public?: boolean;
  approved_at?: string | null;
  published_end_date?: string | null;
  published_precision?: string | null;
}

export interface LifeSummary {
  tracked_products: number;
  supported: number;
  needs_review: number;
  expired_in_window: number;
  pending_approval?: number;
}

export interface LifeResponse {
  default_window: [string, string];
  count: number;
  summary?: LifeSummary;
  items: LifeRow[];
  notice: string;
}

const isoDate = /^\d{4}-\d{2}-\d{2}$/;

/** Public view = approved (published) rows only; admin view = current rows with approval state. */
export function lifecycleQuery(f: LifeFilter, format: "json" | "csv" = "json", scope: "public" | "admin" = "public"): string {
  const p = new URLSearchParams();
  p.set("status", f.status);
  if (f.endFrom && isoDate.test(f.endFrom)) p.set("end_from", f.endFrom);
  if (f.endTo && isoDate.test(f.endTo)) p.set("end_to", f.endTo);
  for (const x of f.products ?? []) p.append("product", x);
  for (const x of f.phases ?? []) p.append("phase", x);
  if (f.q && f.q.trim()) p.set("q", f.q.trim().slice(0, 64));
  if (format === "csv") p.set("format", "csv");
  return `/api/v1/${scope}/lifecycle?${p.toString()}`;
}

/** Only https official links are rendered as links (evidence must be an official https URL). */
export function safeEvidenceUrl(u: string | null): string | null {
  if (!u) return null;
  try {
    const url = new URL(u);
    return url.protocol === "https:" ? url.toString() : null;
  } catch {
    return null;
  }
}

// Month-precision vendor dates (e.g. Ubuntu "May 2029") are stored as the month's last day;
// show only what the source published.
export function formatEndDate(r: Pick<LifeRow, "end_date" | "precision">): string {
  if (!r.end_date) return "—";
  if (r.precision === "month") return r.end_date.slice(0, 7);
  if (r.precision === "year") return r.end_date.slice(0, 4);
  return r.end_date;
}

// License attribution for openly licensed official sources (terms review 2026-11-29, docs/13).
export const sourceAttributions: Record<string, string> = {
  kubernetes: "Kubernetes 릴리스 정보 © The Kubernetes Authors, CC BY 4.0",
  rocky: "Rocky Linux 릴리스 정보 © Rocky Enterprise Software Foundation, CC BY-SA 4.0",
};

export function attributionsFor(rows: Pick<LifeRow, "product_slug">[]): string[] {
  return [...new Set(rows.map((r) => r.product_slug))].sort().flatMap((s) => (sourceAttributions[s] ? [sourceAttributions[s]] : []));
}

// 최종 확인일: the day the official page was last checked, as a KST calendar date.
const kstDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit" });
export function formatCheckedDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);  // naive values are UTC
  return Number.isNaN(d.getTime()) ? "—" : kstDate.format(d);
}

export const entryMethodLabel: Record<string, string> = { auto: "자동 수집", manual: "직접 입력" };

/** Today's date in KST as YYYY-MM-DD (default for the manual entry 최종 확인일). */
export function todayKst(now: Date = new Date()): string {
  return kstDate.format(now);
}

export const approvalLabel: Record<string, string> = { approved: "공개 중", pending: "승인 대기", unpublished: "공개 취소됨" };

/** Ids of rows still waiting for approval (the "대기 항목 모두 승인" button acts on the visible list). */
export function pendingIds(rows: Pick<LifeRow, "id" | "approval">[]): string[] {
  return rows.flatMap((r) => (r.approval === "pending" && r.id ? [r.id] : []));
}
