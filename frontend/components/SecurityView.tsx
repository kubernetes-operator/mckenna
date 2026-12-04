"use client";
// 보안 권고 — public: approved snapshots only; admin: current data + 공개 상태 / 변경됨 + 승인 / 공개 취소.
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { approvalLabel, formatCheckedDate, safeEvidenceUrl } from "@/lib/lifecycle";
import { affectedText, priorityLabel, priorityOptions, securityQuery, severityLabel, type AdvisoryRow } from "@/lib/security";

export function SecurityTable({ rows, admin, selected, toggle }: {
  rows: AdvisoryRow[]; admin?: boolean; selected?: Set<string>; toggle?: (id: string) => void;
}) {
  return (
    <div style={{ overflow: "auto" }}>
      <table>
        <thead><tr>
          {admin ? <th>선택</th> : null}
          <th>우선순위</th><th>권고 ID</th><th>제품</th><th>내용</th><th>심각도</th><th>영향 → 패치</th><th>공개일</th><th>최종 확인</th><th>공식 권고</th>
          {admin ? <th>공개 상태</th> : null}
        </tr></thead>
        <tbody>{rows.map((r) => {
          const href = safeEvidenceUrl(r.source_url);
          return (
            <tr key={`${r.issuer}-${r.advisory_id}`}>
              {admin ? <td>{r.id ? <input type="checkbox" style={{ width: "auto" }} aria-label={`${r.advisory_id} 선택`}
                checked={selected?.has(r.id) ?? false} onChange={() => toggle?.(r.id!)} /> : null}</td> : null}
              <td><span className={`tag ${r.priority === "P0" || r.priority === "P1" ? "urgent" : ""}`}>{priorityLabel[r.priority] ?? r.priority}</span>
                {r.kev ? <><br /><span className="muted">CISA KEV{r.kev_added ? ` ${r.kev_added}` : ""}</span></> : null}</td>
              <td>{r.advisory_id}{r.cves.filter((c) => c !== r.advisory_id).map((c) => <div key={c} className="muted">{c}</div>)}</td>
              <td>{r.product_slug ?? "—"}</td>
              <td>{r.title}{r.withdrawn ? <><br /><span className="tag">철회됨</span></> : null}{r.status ? <><br /><span className="muted">상태: {r.status}</span></> : null}</td>
              <td>{r.severity ? severityLabel[r.severity] ?? r.severity : <span className="muted">미확인</span>}{r.cvss_score !== null ? <span className="muted"> ({r.cvss_score})</span> : null}</td>
              <td>{r.affected.length ? affectedText(r.affected) : <span className="muted">공식 권고 참조</span>}</td>
              <td>{formatCheckedDate(r.published_at)}</td>
              <td>{formatCheckedDate(r.verified_at)}</td>
              <td>{href ? <a className="evidence" href={href} target="_blank" rel="noopener noreferrer">공식 권고</a> : "—"}</td>
              {admin ? <td><span className={`tag ${r.approval !== "approved" ? "urgent" : ""}`}>{approvalLabel[r.approval ?? ""] ?? "—"}</span>
                {r.changed_since_approval ? <><br /><span className="tag urgent">변경됨 · 재승인 필요</span></> : null}</td> : null}
            </tr>
          );
        })}</tbody>
      </table>
      {rows.length === 0 ? <p className="muted">{admin ? "조건에 맞는 권고가 없습니다. 작업 관리에서 '보안 권고'를 수집하세요." : "공개된 보안 권고가 없습니다."}</p> : null}
    </div>
  );
}

interface Summary { total: number; pending: number; changed: number; new_urgent: AdvisoryRow[]; by_priority: Record<string, number> }

export function SecurityView({ admin = false, toast }: { admin?: boolean; toast?: (m: string) => void }) {
  const [priority, setPriority] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {  // ?q= from a dashboard alert link (after hydration, so server and client markup match)
    const v = new URLSearchParams(window.location.search).get("q");
    if (v) setQ(v.slice(0, 64));
  }, []);
  const [state, setState] = useState("all");
  const [rows, setRows] = useState<AdvisoryRow[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [matching, setMatching] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  const scope = admin ? "admin" : "public";

  useEffect(() => {
    api<{ items: AdvisoryRow[]; summary?: Summary; matching?: number }>(securityQuery(scope, { priority, q, state }))
      .then((d) => { setRows(d.items); setSummary(d.summary ?? null); setMatching(d.matching ?? null); setError(null); setSelected(new Set()); })
      .catch((e) => setError(errorText(e)));
  }, [scope, priority, q, state, reload]);

  const toggle = (id: string) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const needs = rows.filter((r) => r.id && (r.approval === "pending" || r.changed_since_approval)).map((r) => r.id!);

  async function act(path: "approve" | "unpublish", ids: string[]) {
    if (!ids.length) return;
    if (path === "unpublish" && !window.confirm(`선택한 ${ids.length}건을 공개 화면에서 내립니다. 계속할까요?`)) return;
    setBusy(true);
    try {
      const r = await api<{ changed: number }>(`/api/v1/admin/security/${path}`, { method: "POST", body: JSON.stringify({ ids }) });
      toast?.(`${path === "approve" ? "승인" : "공개 취소"} ${r.changed}건`);
      setReload((n) => n + 1);
    } catch (e) { toast?.(errorText(e)); } finally { setBusy(false); }
  }

  const count = (p: string) => (admin ? summary?.by_priority[p] ?? 0 : rows.filter((r) => r.priority === p).length);
  return (
    <>
      <div className="grid g3" style={{ marginBottom: 18 }}>
        <div className="card"><div className="muted">P0 실제 악용</div><div className="metric">{count("P0")}</div><div className="muted">CISA KEV 등재</div></div>
        <div className="card"><div className="muted">P1 긴급 · P2 높음</div><div className="metric">{count("P1")} · {count("P2")}</div><div className="muted">제조사·프로젝트 심각도</div></div>
        <div className="card"><div className="muted">{admin ? "승인 대기 · 변경됨" : "전체 공개 권고"}</div><div className="metric">{admin ? `${summary?.pending ?? "—"} · ${summary?.changed ?? "—"}` : rows.length}</div><div className="muted">{admin ? "공개 전 확인 필요" : "공식 출처 기준"}</div></div>
      </div>
      <div className="card">
        <div className="filters">
          <input placeholder="CVE / 권고 ID / 내용 검색" value={q} onChange={(e) => setQ(e.target.value)} />
          <select value={priority} onChange={(e) => setPriority(e.target.value)}>{priorityOptions.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          {admin ? <select value={state} onChange={(e) => setState(e.target.value)}>
            <option value="all">전체</option><option value="pending">승인 대기</option><option value="changed">변경됨(재승인 필요)</option></select>
            : <a href={securityQuery("public", { priority, q }, true)}><button type="button">CSV 내보내기</button></a>}
        </div>
        {admin ? (
          <div className="filters" style={{ alignItems: "center" }}>
            <button type="button" disabled={busy || !selected.size} onClick={() => act("approve", [...selected])}>선택 승인 ({selected.size})</button>
            <button type="button" disabled={busy || !selected.size} onClick={() => act("unpublish", [...selected])}>선택 공개 취소 ({selected.size})</button>
            <button type="button" className="primary" style={{ width: "auto" }} disabled={busy || !needs.length} onClick={() => act("approve", needs)}>
              {`이 목록의 대기·변경 항목 모두 승인 (${needs.length})`}
            </button>
          </div>
        ) : null}
        <p className="muted">우선순위: P0 = CISA KEV 등재(실제 악용), P1 = Critical, P2 = High, P3 = Medium/Low, 미확인 = 심각도 미기재. CVSS만으로 판단하지 않습니다.
          {admin ? " 공개 화면에는 승인 시점의 내용이 나오며, 이후 제조사가 권고를 수정하면 '변경됨'으로 표시됩니다." : " 고객 환경 영향은 별도 확인이 필요합니다."}</p>
        {admin && matching !== null && matching > rows.length ? <p className="muted">조건에 맞는 {matching}건 중 {rows.length}건을 표시합니다. 승인 대기·변경 항목이 항상 먼저 나옵니다. 검색이나 우선순위로 좁혀 보세요.</p> : null}
        {error ? <p className="muted">{error}</p> : <SecurityTable rows={rows} admin={admin} selected={selected} toggle={toggle} />}
        {rows.some((r) => r.issuer === "redhat") ? <p className="muted">출처: Red Hat security data © Red Hat, Inc., CC BY 4.0 (access.redhat.com/security/data)</p> : null}
      </div>
    </>
  );
}
