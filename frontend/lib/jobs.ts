// 작업 관리 (collection jobs) types and labels.
export interface RunProduct { ok: boolean; error: string | null; added: number; revised: number }

export interface JobRun {
  id: string;
  job?: string;
  status: string;
  mode: string;
  trigger: "manual" | "scheduled" | "cli";
  triggered_by: string;
  started_at: string | null;
  finished_at: string | null;
  added: number;
  revised: number;
  unchanged: number;
  products: Record<string, RunProduct>;
  gaps: { product?: string; source?: string; reason: string }[];
}

export interface JobType { type: string; label: string; targets: string[] }

export interface JobsResponse {
  sources: string[];
  jobs?: JobType[];
  schedule: string | null;
  last_scheduled: JobRun | null;
  runs: JobRun[];
  security_watch?: { enabled: boolean; interval_minutes: number; updated_by: string | null; updated_at: string | null };
}

export const jobLabel: Record<string, string> = { eos: "EOS", versions: "버전", security: "보안 권고", kubespray: "Kubespray", news: "기술 뉴스" };
export const triggerLabel: Record<string, string> = { manual: "수동 (지금 수집)", scheduled: "정기", cli: "명령줄" };
export const runStatusLabel: Record<string, string> = {
  succeeded: "성공", partial: "일부 실패", failed: "실패", running: "실행 중", queued: "대기", canceled: "취소",
};

const kst = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
});

/** Run start time in KST (naive server values are UTC). */
export function formatRunTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
  return Number.isNaN(d.getTime()) ? "—" : kst.format(d);
}
