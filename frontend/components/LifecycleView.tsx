"use client";
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import {
  approvalLabel, attributionsFor, dateKindLabel, entryMethodLabel, formatCheckedDate, formatEndDate, lifecycleQuery, pendingIds,
  phaseLabels, provenanceLabel, rowStatusLabel, safeEvidenceUrl, statusOptions,
  type LifeFilter, type LifeResponse, type LifeRow, type LifeStatus, type LifeSummary,
} from "@/lib/lifecycle";

// Mockup Lifecycle page: metric("추적 제품"), metric("지원 중"), metric("확인 필요") in a .grid.g3 row.
// Values are real counts over the default 5-year window (mockup showed DEMO numbers with "예시").
export function LifecycleSummary({ s }: { s: LifeSummary | undefined }) {
  const v = (n: number | undefined) => (n === undefined ? "—" : String(n));
  return (
    <div className="grid g3" style={{ marginBottom: 18 }}>
      <div className="card"><div className="muted">추적 제품</div><div className="metric">{v(s?.tracked_products)}</div><div className="muted">최근 5년 범위</div></div>
      <div className="card"><div className="muted">지원 중</div><div className="metric">{v(s?.supported)}</div><div className="muted">공식·계산 근거</div></div>
      <div className="card"><div className="muted">확인 필요</div><div className="metric">{v(s?.needs_review)}</div><div className="muted">근거 미확인</div></div>
    </div>
  );
}

interface Approval {
  selected: Set<string>;
  toggle: (id: string) => void;
}

export function LifecycleTable({ rows, approval }: { rows: LifeRow[]; approval?: Approval }) {
  return (
    <div style={{ overflow: "auto" }}>
      <table>
        <thead>
          <tr>
            {approval ? <th>선택</th> : null}
            <th>제품</th><th>버전</th><th>지원 단계</th><th>지원 종료일</th><th>상태</th><th>근거 구분</th><th>최종 확인일</th><th>확인 페이지</th>
            {approval ? <th>공개 상태</th> : null}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const href = safeEvidenceUrl(r.source_url);
            const pending = r.approval === "pending";
            const attention = r.approval !== "approved";
            return (
              <tr key={`${r.product_slug}-${r.branch}-${r.phase}-${r.edition ?? ""}-${i}`}>
                {approval ? (
                  <td>
                    {r.id ? (
                      <input type="checkbox" aria-label={`${r.product} ${r.branch} 선택`} style={{ width: "auto" }}
                             checked={approval.selected.has(r.id)} onChange={() => approval.toggle(r.id!)} />
                    ) : null}
                  </td>
                ) : null}
                <td>{r.product}{r.edition ? ` · ${r.edition}` : ""}{r.distribution ? ` · ${r.distribution}` : ""}</td>
                <td>{r.branch}</td>
                <td>{phaseLabels[r.phase] ?? r.phase}{r.support_conditions ? <><br /><span className="muted">{r.support_conditions}</span></> : null}</td>
                <td>{formatEndDate(r)}{r.end_date ? <span className="muted"> ({dateKindLabel[r.date_kind] ?? r.date_kind})</span> : null}</td>
                <td><span className={`tag ${r.status === "expired" ? "urgent" : ""}`}>{rowStatusLabel[r.status] ?? r.status}</span></td>
                <td>
                  {provenanceLabel[r.provenance] ?? r.provenance}
                  {r.entry_method ? <><br /><span className="muted">{entryMethodLabel[r.entry_method] ?? r.entry_method}</span></> : null}
                  {r.provenance === "calculated" && r.calculation_basis ? <><br /><span className="muted">{r.calculation_basis}</span></> : null}
                </td>
                <td>{formatCheckedDate(r.verified_at)}</td>
                <td>
                  {href ? (
                    <a className="evidence" href={href} target="_blank" rel="noopener noreferrer">확인 페이지</a>
                  ) : <span className="muted">근거 미확인</span>}
                </td>
                {approval ? (
                  <td>
                    <span className={`tag ${attention ? "urgent" : ""}`}>{approvalLabel[r.approval ?? ""] ?? "—"}</span>
                    {pending && r.published_precision ? (
                      <><br /><span className="muted">현재 공개: {formatEndDate({ end_date: r.published_end_date ?? null, precision: r.published_precision })}</span></>
                    ) : null}
                  </td>
                ) : null}
              </tr>
            );
          })}
        </tbody>
      </table>
      {rows.length === 0 ? <p className="muted">조건에 맞는 항목이 없습니다.</p> : null}
      {attributionsFor(rows).map((a) => <p key={a} className="muted">출처: {a}</p>)}
    </div>
  );
}

interface ApproveResult { approved: number; already: number; refused: number }
interface UnpublishResult { unpublished: number; not_public: number; refused: number }

export function LifecycleView({ refreshKey = 0, admin = false, toast }: { refreshKey?: number; admin?: boolean; toast?: (m: string) => void } = {}) {
  const [filter, setFilter] = useState<LifeFilter>({ status: "all" });
  const [data, setData] = useState<LifeResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const scope = admin ? "admin" : "public";

  useEffect(() => {
    let alive = true;
    api<LifeResponse>(lifecycleQuery(filter, "json", scope))
      .then((d) => alive && (setData(d), setError(null), setSelected(new Set())))
      .catch((e) => alive && setError(errorText(e)));
    return () => { alive = false; };
  }, [filter, refreshKey, reload, scope]);

  const set = (patch: Partial<LifeFilter>) => setFilter((f) => ({ ...f, ...patch }));
  const toggle = (id: string) => setSelected((s) => {
    const n = new Set(s);
    if (n.has(id)) n.delete(id); else n.add(id);
    return n;
  });

  async function approve(ids: string[]) {
    if (!ids.length) return;
    setBusy(true);
    try {
      const r = await api<ApproveResult>("/api/v1/admin/lifecycle/approve", { method: "POST", body: JSON.stringify({ ids }) });
      toast?.(`승인 ${r.approved}건 공개${r.refused ? ` · ${r.refused}건은 최신 기록이 아니어서 제외` : ""}`);
      setReload((n) => n + 1);
    } catch (e) {
      toast?.(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function unpublish(ids: string[]) {
    if (!ids.length) return;
    if (!window.confirm(`선택한 ${ids.length}건을 공개 화면에서 내립니다. 다시 승인하기 전까지 공개되지 않습니다. 계속할까요?`)) return;
    setBusy(true);
    try {
      const r = await api<UnpublishResult>("/api/v1/admin/lifecycle/unpublish", { method: "POST", body: JSON.stringify({ ids }) });
      toast?.(`공개 취소 ${r.unpublished}건${r.not_public ? ` · ${r.not_public}건은 이미 비공개` : ""}`);
      setReload((n) => n + 1);
    } catch (e) {
      toast?.(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const rows = data?.items ?? [];
  const pending = admin ? pendingIds(rows) : [];

  return (
    <>
    <LifecycleSummary s={data?.summary} />
    <div className="card">
      <div className="filters">
        <input placeholder="제품 검색" defaultValue={filter.q}
               onChange={(e) => set({ q: e.target.value })} />
        <select value={filter.status} onChange={(e) => set({ status: e.target.value as LifeStatus })}>
          {statusOptions.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <input type="date" aria-label="종료일 시작" style={{ maxWidth: 170 }} value={filter.endFrom ?? ""}
               onChange={(e) => set({ endFrom: e.target.value || undefined })} />
        <input type="date" aria-label="종료일 끝" style={{ maxWidth: 170 }} value={filter.endTo ?? ""}
               onChange={(e) => set({ endTo: e.target.value || undefined })} />
        <a href={lifecycleQuery(filter, "csv", scope)}><button type="button">CSV 내보내기</button></a>
      </div>
      {admin ? (
        <div className="filters" style={{ alignItems: "center" }}>
          <span>승인 대기 <b>{data?.summary?.pending_approval ?? "—"}</b>건 (전체) · 이 목록 {pending.length}건</span>
          <button type="button" disabled={busy || selected.size === 0} onClick={() => approve([...selected])}>
            선택 승인 ({selected.size})
          </button>
          <button type="button" disabled={busy || selected.size === 0} onClick={() => unpublish([...selected])}>
            선택 공개 취소 ({selected.size})
          </button>
          <button type="button" className="primary" style={{ width: "auto" }} disabled={busy || pending.length === 0}
                  onClick={() => approve(pending)}>
            {busy ? "승인 중…" : `이 목록의 대기 항목 모두 승인 (${pending.length})`}
          </button>
        </div>
      ) : null}
      <p className="muted">
        {data ? `기본 검색 범위 ${data.default_window[0]} ~ ${data.default_window[1]} (최근 5년 종료 이력) · ` : ""}
        종료일 내림차순 · 공식 근거가 확인되지 않은 날짜는 미확인으로 표시합니다. 과거 5년 전체 확보를 보장하지 않습니다.
        {admin ? " 공개 화면에는 승인한 항목만 표시되며, 날짜가 바뀐 항목은 다시 승인할 때까지 이전에 승인한 날짜가 공개됩니다. 공개 취소한 항목은 다시 승인하면 공개됩니다." : ""}
      </p>
      {error ? <p className="muted">{error}</p> : <LifecycleTable rows={rows} approval={admin ? { selected, toggle } : undefined} />}
    </div>
    </>
  );
}
