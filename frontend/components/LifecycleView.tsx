"use client";
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import {
  attributionsFor, dateKindLabel, entryMethodLabel, formatCheckedDate, formatEndDate, lifecycleQuery, phaseLabels, provenanceLabel, rowStatusLabel, safeEvidenceUrl, statusOptions,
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

export function LifecycleTable({ rows }: { rows: LifeRow[] }) {
  return (
    <div style={{ overflow: "auto" }}>
      <table>
        <thead>
          <tr>
            <th>제품</th><th>버전</th><th>지원 단계</th><th>지원 종료일</th><th>상태</th><th>근거 구분</th><th>최종 확인일</th><th>확인 페이지</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const href = safeEvidenceUrl(r.source_url);
            return (
              <tr key={`${r.product_slug}-${r.branch}-${r.phase}-${r.edition ?? ""}-${i}`}>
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

export function LifecycleView({ refreshKey = 0 }: { refreshKey?: number } = {}) {
  const [filter, setFilter] = useState<LifeFilter>({ status: "all" });
  const [data, setData] = useState<LifeResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api<LifeResponse>(lifecycleQuery(filter))
      .then((d) => alive && (setData(d), setError(null)))
      .catch((e) => alive && setError(errorText(e)));
    return () => { alive = false; };
  }, [filter, refreshKey]);

  const set = (patch: Partial<LifeFilter>) => setFilter((f) => ({ ...f, ...patch }));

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
        <a href={lifecycleQuery(filter, "csv")}><button type="button">CSV 내보내기</button></a>
      </div>
      <p className="muted">
        {data ? `기본 검색 범위 ${data.default_window[0]} ~ ${data.default_window[1]} (최근 5년 종료 이력) · ` : ""}
        종료일 내림차순 · 공식 근거가 확인되지 않은 날짜는 미확인으로 표시합니다. 과거 5년 전체 확보를 보장하지 않습니다.
      </p>
      {error ? <p className="muted">{error}</p> : <LifecycleTable rows={data?.items ?? []} />}
    </div>
    </>
  );
}
