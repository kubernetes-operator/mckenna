"use client";
// Admin Lifecycle (existing v0.2 menu) + v0.3 historical backfill trigger and coverage/gap report.
import { useState } from "react";
import { LifecycleView } from "@/components/LifecycleView";
import { ManualLifecycleEntry } from "@/components/ManualLifecycleEntry";
import { AdminShell, Heading } from "@/components/Shell";
import { useToast } from "@/components/Toast";
import { api, errorText } from "@/lib/api";

interface Job {
  job_id: string; status: string; range: [string, string]; added: number; revised: number; unchanged: number;
  gaps: { product?: string; source?: string; reason: string }[];
}

export default function AdminLifecyclePage() {
  const [products, setProducts] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [toastNode, toast] = useToast();

  async function run() {
    const body = {
      type: "lifecycle_backfill", mode: from || to ? "manual" : "initial",
      idempotency_key: `backfill-${crypto.randomUUID()}`,
      products: products.split(",").map((x) => x.trim()).filter(Boolean),
      range_start: from || undefined, range_end: to || undefined,
    };
    setBusy(true);
    try {
      setJob(await api<Job>("/api/v1/admin/jobs", { method: "POST", body: JSON.stringify(body) }));
      toast("Backfill 완료");
      setRefresh((n) => n + 1);
    } catch (e) { toast(errorText(e)); } finally { setBusy(false); }
  }

  return (
    <AdminShell>
      <Heading title="EOS / Lifecycle" sub="지원 종료 이력 · 최근 5년 Historical Backfill · 공식 근거 기반" />
      <div className="card editor" style={{ marginBottom: 18 }}>
        <h2>과거 EOS Backfill</h2>
        <label htmlFor="bfProducts">제품 (쉼표 구분 slug)</label>
        <input id="bfProducts" value={products} placeholder="비우면 설정된 자동 수집 출처 전체 (기본: kubernetes, rocky, ubuntu)" onChange={(e) => setProducts(e.target.value)} />
        <div className="grid g3" style={{ gap: 10 }}>
          <div><label htmlFor="bfFrom">시작일 (기본: 5년 전)</label><input id="bfFrom" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
          <div><label htmlFor="bfTo">종료일 (기본: 오늘)</label><input id="bfTo" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></div>
        </div>
        <button className="primary" style={{ width: "auto" }} onClick={run} disabled={busy}>{busy ? "공식 출처 확인 중…" : "Backfill 실행"}</button>
        <p className="muted">공식 출처에서 확인된 날짜만 저장합니다. 확인되지 않은 항목은 미확인으로 남기며, 기존 이력은 삭제·덮어쓰기 하지 않습니다.</p>
        {job ? (
          <div className="section">
            <p>상태 <span className="tag">{job.status}</span> · 범위 {job.range[0]} ~ {job.range[1]} · 추가 {job.added} · 변경 {job.revised} · 동일 {job.unchanged}</p>
            {job.gaps.length ? (
              <table>
                <thead><tr><th>제품</th><th>출처</th><th>누락 / 실패 사유</th></tr></thead>
                <tbody>{job.gaps.map((g, i) => <tr key={i}><td>{g.product ?? "—"}</td><td>{g.source ?? "—"}</td><td>{g.reason}</td></tr>)}</tbody>
              </table>
            ) : null}
          </div>
        ) : null}
      </div>
      <ManualLifecycleEntry toast={toast} onSaved={() => setRefresh((n) => n + 1)} />
      <LifecycleView refreshKey={refresh} admin toast={toast} />
      {toastNode}
    </AdminShell>
  );
}
