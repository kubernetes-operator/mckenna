"use client";
// 버전 추적 — mockup v0.3 Versions page (3 metric cards + table + CSV). Public: approved rows only.
// Admin: same rows with 공개 상태, select + 승인 / 공개 취소 (auto publish OFF).
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { formatCheckedDate, safeEvidenceUrl } from "@/lib/lifecycle";
import { approvalLabel } from "@/lib/lifecycle";
import { kindLabel, recentReleases, supportLabel, type VersionProduct } from "@/lib/versions";

export function VersionsTable({ items, admin, selected, toggle }: {
  items: VersionProduct[]; admin?: boolean; selected?: Set<string>; toggle?: (id: string) => void;
}) {
  return (
    <div style={{ overflow: "auto" }}>
      <table>
        <thead><tr>
          {admin ? <th>선택</th> : null}
          <th>제품</th><th>구분</th><th>버전</th><th>릴리스일</th><th>지원 상태</th><th>최종 확인일</th><th>공식 출처</th>
          {admin ? <th>공개 상태</th> : null}
        </tr></thead>
        <tbody>
          {items.flatMap((it) => it.rows.map((r, i) => {
            const href = safeEvidenceUrl(r.source_url);
            return (
              <tr key={`${it.product_slug}-${r.version}-${r.channel}`}>
                {admin ? <td>{r.id ? <input type="checkbox" style={{ width: "auto" }} aria-label={`${it.product} ${r.version} 선택`}
                  checked={selected?.has(r.id) ?? false} onChange={() => toggle?.(r.id!)} /> : null}</td> : null}
                <td>{i === 0 ? it.product : ""}</td>
                <td>{kindLabel[r.kind] ?? r.kind}</td>
                <td>{r.version}</td>
                <td>{r.released_at ? formatCheckedDate(r.released_at) : "—"}</td>
                <td>{r.support ? <span className={`tag ${r.support === "ended" ? "urgent" : ""}`}>{supportLabel[r.support]}</span>
                  : <span className="muted">{admin ? "—" : "EOS 미확인"}</span>}{r.eos_end_date ? <span className="muted"> ~{r.eos_end_date}</span> : null}</td>
                <td>{formatCheckedDate(r.verified_at)}</td>
                <td>{href ? <a className="evidence" href={href} target="_blank" rel="noopener noreferrer">릴리스 페이지</a> : <span className="muted">근거 미확인</span>}</td>
                {admin ? <td><span className={`tag ${r.approval !== "approved" ? "urgent" : ""}`}>{approvalLabel[r.approval ?? ""] ?? "—"}</span></td> : null}
              </tr>
            );
          }))}
        </tbody>
      </table>
      {items.every((it) => it.rows.length === 0) ? <p className="muted">표시할 버전이 없습니다{admin ? " — 작업 관리에서 '버전' 수집을 실행하세요." : "."}</p> : null}
    </div>
  );
}

export function VersionsView({ admin = false, toast }: { admin?: boolean; toast?: (m: string) => void }) {
  const [items, setItems] = useState<VersionProduct[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<{ items: VersionProduct[] }>(admin ? "/api/v1/admin/versions" : "/api/v1/public/versions")
      .then((d) => { setItems(d.items); setError(null); setSelected(new Set()); })
      .catch((e) => setError(errorText(e)));
  }, [admin, reload]);

  const shown = items.filter((it) => !q || `${it.product} ${it.product_slug}`.toLowerCase().includes(q.toLowerCase()));
  const pending = shown.flatMap((it) => it.rows.filter((r) => r.approval === "pending" && r.id).map((r) => r.id!));
  const toggle = (id: string) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  async function act(path: "approve" | "unpublish", ids: string[]) {
    if (!ids.length) return;
    if (path === "unpublish" && !window.confirm(`선택한 ${ids.length}건을 공개 화면에서 내립니다. 계속할까요?`)) return;
    setBusy(true);
    try {
      const r = await api<{ changed: number }>(`/api/v1/admin/versions/${path}`, { method: "POST", body: JSON.stringify({ ids }) });
      toast?.(`${path === "approve" ? "승인" : "공개 취소"} ${r.changed}건`);
      setReload((n) => n + 1);
    } catch (e) { toast?.(errorText(e)); } finally { setBusy(false); }
  }

  const products = items.filter((it) => it.rows.length > 0).length;
  return (
    <>
      <div className="grid g3" style={{ marginBottom: 18 }}>
        <div className="card"><div className="muted">추적 제품</div><div className="metric">{products}</div><div className="muted">공식 GitHub 릴리스</div></div>
        <div className="card"><div className="muted">최근 7일 신규 릴리스</div><div className="metric">{recentReleases(items)}</div><div className="muted">안정판 기준</div></div>
        <div className="card"><div className="muted">{admin ? "승인 대기" : "사전 릴리스"}</div><div className="metric">{admin ? items.reduce((n, it) => n + it.rows.filter((r) => r.approval === "pending").length, 0) : items.reduce((n, it) => n + it.rows.filter((r) => r.kind === "prerelease").length, 0)}</div><div className="muted">{admin ? "공개 전 확인 필요" : "RC / beta"}</div></div>
      </div>
      <div className="card">
        <div className="filters">
          <input placeholder="제품 검색" value={q} onChange={(e) => setQ(e.target.value)} />
          {admin ? null : <a href="/api/v1/public/versions?format=csv"><button type="button">CSV 내보내기</button></a>}
        </div>
        {admin ? (
          <div className="filters" style={{ alignItems: "center" }}>
            <button type="button" disabled={busy || !selected.size} onClick={() => act("approve", [...selected])}>선택 승인 ({selected.size})</button>
            <button type="button" disabled={busy || !selected.size} onClick={() => act("unpublish", [...selected])}>선택 공개 취소 ({selected.size})</button>
            <button type="button" className="primary" style={{ width: "auto" }} disabled={busy || !pending.length} onClick={() => act("approve", pending)}>
              {`이 목록의 대기 항목 모두 승인 (${pending.length})`}
            </button>
          </div>
        ) : null}
        <p className="muted">각 버전은 프로젝트 공식 GitHub 릴리스 페이지 기준입니다. 최신 안정판, 최근 minor별 최신 패치, 더 새로운 사전 릴리스를 보여 줍니다.
          지원 상태는 승인된 EOS 기록이 있는 경우에만 표시합니다.{admin ? " 공개 화면에는 승인한 버전만 나옵니다." : ""}</p>
        {error ? <p className="muted">{error}</p> : <VersionsTable items={shown} admin={admin} selected={selected} toggle={toggle} />}
      </div>
    </>
  );
}
