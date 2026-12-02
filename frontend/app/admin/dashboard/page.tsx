"use client";
// 대시보드 — mockup dashboard: metric cards + 확인 필요 항목 + 다가오는 EOS + 최근 수집.
import Link from "next/link";
import { useEffect, useState } from "react";
import { AdminShell, Heading } from "@/components/Shell";
import { api, errorText } from "@/lib/api";
import { formatRunTime, jobLabel, runStatusLabel, triggerLabel, type JobRun } from "@/lib/jobs";
import { formatEndDate, phaseLabels, safeEvidenceUrl } from "@/lib/lifecycle";

interface Dash {
  metrics: { tracked_products: number; new_releases_7d: number; pending_approval: number; eos_within_90d: number; security_pending: number; security_urgent_new: number };
  pending: { lifecycle: number; versions: number; security: number };
  security_watch: { enabled: boolean };
  notifications: { id: string; kind: string; level: string; title: string; link: string | null; created_at: string }[];
  stale_jobs: { job: string; last_success: string | null; last_status: string | null }[];
  upcoming_eos: { product: string; branch: string; phase: string; end_date: string; precision: string; days_left: number; bucket: number; source_url: string | null }[];
  recent_runs: JobRun[];
  failed_sources: string[];
  security: { new_urgent: { advisory_id: string; title: string; priority: string; source_url: string }[]; by_priority: Record<string, number> };
}

export default function AdminDashboard() {
  const [d, setD] = useState<Dash | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  useEffect(() => { api<Dash>("/api/v1/admin/dashboard").then(setD).catch((e) => setError(errorText(e))); }, [reload]);
  async function markRead(ids: string[]) {
    try { await api("/api/v1/admin/notifications/read", { method: "POST", body: JSON.stringify({ ids }) }); setReload((n) => n + 1); }
    catch (e) { setError(errorText(e)); }
  }
  const m = d?.metrics;
  const v = (n: number | undefined) => (n === undefined ? "—" : String(n));
  return (
    <AdminShell>
      <Heading title="대시보드" sub="승인 대기 · 다가오는 EOS · 최근 수집 상태" />
      {error ? <p className="muted">{error}</p> : null}
      {d && d.notifications.length ? (
        <div className="card" style={{ marginBottom: 18 }}>
          <div className="row"><h2>알림</h2><button type="button" onClick={() => markRead(d.notifications.map((n) => n.id))}>모두 확인</button></div>
          {d.notifications.map((n) => (
            <div className="line" key={n.id}>
              <span className={`tag ${n.level === "info" ? "" : "urgent"}`}>{n.level === "urgent" ? "긴급" : n.level === "warn" ? "확인 필요" : "안내"}</span>{" "}
              {n.link && n.link.startsWith("/admin/") ? <Link href={n.link}>{n.title}</Link> : n.title}
              <span className="muted"> · {formatRunTime(n.created_at)}</span>{" "}
              <a href="#" onClick={(e) => { e.preventDefault(); markRead([n.id]); }}>확인</a>
            </div>
          ))}
        </div>
      ) : null}
      <div className="grid g4" style={{ marginBottom: 18 }}>
        <div className="card"><div className="muted">추적 제품</div><div className="metric">{v(m?.tracked_products)}</div><div className="muted">버전·EOS 수집 대상</div></div>
        <div className="card"><div className="muted">최근 7일 신규 릴리스</div><div className="metric">{v(m?.new_releases_7d)}</div><div className="muted">안정판</div></div>
        <div className="card"><div className="muted">승인 대기</div><div className="metric">{v(m?.pending_approval)}</div><div className="muted">EOS {v(d?.pending.lifecycle)} · 버전 {v(d?.pending.versions)} · 보안 {v(d?.pending.security)}</div></div>
        <div className="card"><div className="muted">새 긴급 보안 권고 (7일)</div><div className="metric">{v(m?.security_urgent_new)}</div><div className="muted">P0·P1 · 감시 {d?.security_watch.enabled ? "켜짐" : "꺼짐"}</div></div>
        <div className="card"><div className="muted">90일 이내 EOS</div><div className="metric">{v(m?.eos_within_90d)}</div><div className="muted">공개 승인된 기록 기준</div></div>
      </div>
      <div className="grid split">
        <div className="card">
          <h2>다가오는 EOS (180일 이내)</h2>
          <table>
            <thead><tr><th>제품</th><th>버전</th><th>단계</th><th>종료일</th><th>남은 기간</th><th>근거</th></tr></thead>
            <tbody>{(d?.upcoming_eos ?? []).map((e, i) => {
              const href = safeEvidenceUrl(e.source_url);
              return (
                <tr key={i}><td>{e.product}</td><td>{e.branch}</td><td>{phaseLabels[e.phase] ?? e.phase}</td>
                  <td>{formatEndDate({ end_date: e.end_date, precision: e.precision })}</td>
                  <td><span className={`tag ${e.bucket <= 30 ? "urgent" : ""}`}>D-{e.days_left}</span></td>
                  <td>{href ? <a className="evidence" href={href} target="_blank" rel="noopener noreferrer">확인 페이지</a> : "—"}</td></tr>
              );
            })}</tbody>
          </table>
          {d && d.upcoming_eos.length === 0 ? <p className="muted">180일 이내 종료 예정인 공개 EOS가 없습니다.</p> : null}
        </div>
        <div className="card">
          <h2>확인 필요</h2>
          <div className="line"><Link href="/admin/lifecycle">EOS 승인 대기 {v(d?.pending.lifecycle)}건</Link></div>
          <div className="line"><Link href="/admin/versions">버전 승인 대기 {v(d?.pending.versions)}건</Link></div>
          <div className="line">{d?.failed_sources.length ? <Link href="/admin/sources">최근 수집 실패 출처: {d.failed_sources.join(", ")}</Link> : <span className="muted">최근 수집 실패 없음</span>}</div>
          {(d?.stale_jobs ?? []).map((j) => <div className="line" key={j.job}><span className="tag urgent">정기 수집 지연</span>{" "}
            <Link href="/admin/jobs">{jobLabel[j.job] ?? j.job}: 마지막 성공 {j.last_success ? formatRunTime(j.last_success) : "없음"}</Link></div>)}
          <div className="line"><Link href="/admin/security">보안 권고 승인 대기 {v(d?.pending.security)}건</Link></div>
          {(d?.security.new_urgent ?? []).map((a) => {
            const href = safeEvidenceUrl(a.source_url);
            return <div className="line" key={a.advisory_id}><span className="tag urgent">{a.priority}</span> {a.advisory_id} {a.title}
              {href ? <> · <a className="evidence" href={href} target="_blank" rel="noopener noreferrer">공식 권고</a></> : null}</div>;
          })}
        </div>
      </div>
      <div className="card section">
        <div className="row"><h2>최근 수집</h2><Link href="/admin/jobs"><button type="button">작업 관리</button></Link></div>
        <table>
          <thead><tr><th>시작</th><th>종류</th><th>방식</th><th>상태</th><th>추가</th></tr></thead>
          <tbody>{(d?.recent_runs ?? []).map((r) => (
            <tr key={r.id}><td>{formatRunTime(r.started_at)}</td><td>{jobLabel[r.job ?? "eos"] ?? r.job}</td>
              <td>{triggerLabel[r.trigger] ?? r.trigger}</td>
              <td><span className={`tag ${r.status === "succeeded" ? "" : "urgent"}`}>{runStatusLabel[r.status] ?? r.status}</span></td>
              <td>{r.added}</td></tr>
          ))}</tbody>
        </table>
      </div>
    </AdminShell>
  );
}
