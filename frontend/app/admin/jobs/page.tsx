"use client";
// 작업 관리: 정기 자동 수집 일정 + "지금 수집" 버튼(긴급 상황용 수동 수집) + 최근 수집 이력.
// Collected facts are never published automatically: new/changed EOS rows wait for approval.
import { useCallback, useEffect, useState } from "react";
import { AdminShell, Heading } from "@/components/Shell";
import { useToast } from "@/components/Toast";
import { api, errorText } from "@/lib/api";
import { formatRunTime, jobLabel, runStatusLabel, triggerLabel, type JobsResponse } from "@/lib/jobs";

export default function AdminJobsPage() {
  const [data, setData] = useState<JobsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [toastNode, toast] = useToast();

  const load = useCallback(() => {
    api<JobsResponse>("/api/v1/admin/jobs").then((d) => { setData(d); setError(null); }).catch((e) => setError(errorText(e)));
  }, []);
  useEffect(load, [load]);

  async function collectNow() {
    setBusy(true);
    const types = (data?.jobs ?? []).map((j) => j.type).filter((t) => picked.size === 0 || picked.has(t));
    const done: string[] = [];
    try {
      for (const type of types) {  // one after another; each run is recorded separately
        const r = await api<{ status: string; added: number; revised: number; unchanged: number }>("/api/v1/admin/jobs", {
          method: "POST",
          body: JSON.stringify({ type, mode: "manual", idempotency_key: `now-${crypto.randomUUID()}`, products: [] }),
        });
        const label = data?.jobs?.find((j) => j.type === type)?.label ?? type;
        done.push(`${label} ${runStatusLabel[r.status] ?? r.status} (추가 ${r.added})`);
      }
      toast(done.join(" · "));
    } catch (e) {
      toast([...done, errorText(e)].join(" · "));
    } finally {
      setBusy(false);
      load();
    }
  }

  async function toggleWatch() {
    setBusy(true);
    try {
      const r = await api<{ enabled: boolean }>("/api/v1/admin/security/watch", {
        method: "PUT", body: JSON.stringify({ enabled: !data?.security_watch?.enabled }) });
      toast(r.enabled ? "보안 감시를 켰습니다" : "보안 감시를 껐습니다");
      load();
    } catch (e) { toast(errorText(e)); } finally { setBusy(false); }
  }

  const toggle = (p: string) => setPicked((s) => { const n = new Set(s); if (n.has(p)) n.delete(p); else n.add(p); return n; });
  const jobTypes = data?.jobs ?? [];
  const last = data?.last_scheduled;

  return (
    <AdminShell>
      <Heading title="작업 관리" sub="정기 자동 수집 · 긴급 시 지금 수집 · 수집 이력" />
      <div className="grid g3" style={{ marginBottom: 18 }}>
        <div className="card"><div className="muted">자동 수집 대상</div><div className="metric">{data ? jobTypes.reduce((n, j) => n + j.targets.length, 0) : "—"}</div><div className="muted">{jobTypes.map((j) => `${j.label} ${j.targets.length}`).join(" · ") || "꺼짐"}</div></div>
        <div className="card"><div className="muted">정기 수집 일정</div><div className="metric" style={{ fontSize: 20 }}>{data ? data.schedule ?? "설정 안 됨" : "—"}</div><div className="muted">Kubernetes CronJob</div></div>
        <div className="card"><div className="muted">마지막 정기 수집</div><div className="metric" style={{ fontSize: 20 }}>{last ? formatRunTime(last.started_at) : "—"}</div><div className="muted">{last ? runStatusLabel[last.status] ?? last.status : "아직 실행 기록 없음"}</div></div>
      </div>

      <div className="card editor" style={{ marginBottom: 18 }}>
        <h2>지금 수집</h2>
        <p className="muted">긴급 상황 등 정기 일정까지 기다릴 수 없을 때 공식 출처를 바로 다시 확인합니다. 선택하지 않으면 전체를 수집합니다.
          새로 들어온 정보는 EOS / 버전 추적 화면에서 승인해야 공개됩니다.</p>
        <div className="filters" style={{ alignItems: "center" }}>
          {jobTypes.map((j) => (
            <label key={j.type} style={{ display: "inline-flex", gap: 6, alignItems: "center", margin: 0 }}>
              <input type="checkbox" style={{ width: "auto" }} checked={picked.has(j.type)} onChange={() => toggle(j.type)} />{j.label}
            </label>
          ))}
          <button className="primary" style={{ width: "auto" }} onClick={collectNow} disabled={busy || jobTypes.length === 0}>
            {busy ? "공식 출처 확인 중…" : picked.size ? `선택한 ${picked.size}개 지금 수집` : "전체 지금 수집"}
          </button>
        </div>
      </div>

      <div className="card editor" style={{ marginBottom: 18 }}>
        <h2>보안 감시</h2>
        <p className="muted">켜면 {data?.security_watch?.interval_minutes ?? 15}분마다 공식 보안 권고와 CISA KEV를 확인해 신규·변경 권고를 찾습니다(Kubernetes CronJob).
          새로 찾은 권고는 보안 권고 화면에서 승인해야 공개됩니다. 긴급 시에는 위의 `지금 수집`에서 "보안 권고"만 골라 바로 실행하세요.</p>
        <div className="filters" style={{ alignItems: "center" }}>
          <span>현재: <b>{data?.security_watch?.enabled ? "켜짐" : "꺼짐"}</b>
            {data?.security_watch?.updated_by ? <span className="muted"> · {data.security_watch.updated_by} {formatRunTime(data.security_watch.updated_at)}</span> : null}</span>
          <button type="button" disabled={busy || !data} onClick={toggleWatch}>{data?.security_watch?.enabled ? "보안 감시 끄기" : "보안 감시 켜기"}</button>
        </div>
      </div>

      <div className="card">
        <h2>수집 이력</h2>
        {error ? <p className="muted">{error}</p> : (
          <div style={{ overflow: "auto" }}>
            <table>
              <thead><tr><th>시작</th><th>종류</th><th>방식</th><th>실행</th><th>상태</th><th>제품별 결과</th><th>추가</th><th>변경</th><th>동일</th></tr></thead>
              <tbody>
                {(data?.runs ?? []).map((r) => (
                  <tr key={r.id}>
                    <td>{formatRunTime(r.started_at)}</td>
                    <td>{jobLabel[r.job ?? "eos"] ?? r.job}</td>
                    <td><span className="tag">{triggerLabel[r.trigger] ?? r.trigger}</span></td>
                    <td>{r.trigger === "manual" ? r.triggered_by : "—"}</td>
                    <td><span className={`tag ${r.status === "succeeded" ? "" : "urgent"}`}>{runStatusLabel[r.status] ?? r.status}</span></td>
                    <td>{Object.entries(r.products).map(([p, v]) => (
                      <div key={p}>{p}: {v.ok ? `정상 (+${v.added}${v.revised ? `, 변경 ${v.revised}` : ""})` : <span className="muted">실패 — {v.error}</span>}</div>
                    ))}</td>
                    <td>{r.added}</td><td>{r.revised}</td><td>{r.unchanged}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data && data.runs.length === 0 ? <p className="muted">아직 수집 기록이 없습니다.</p> : null}
          </div>
        )}
      </div>
      {toastNode}
    </AdminShell>
  );
}
