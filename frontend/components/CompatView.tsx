"use client";
// Kubespray 호환성 — mockup v0.3: 컴포넌트 × Release A/B × Upstream × 내부 검증 × 공식 출처.
// Every version links to the exact file line at the tag's commit. Unknown values are shown as 미확인.
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { approvalLabel, formatCheckedDate, safeEvidenceUrl } from "@/lib/lifecycle";

interface Cell { version: string | null; source_url: string | null; file_path: string | null; line: number | null; variable: string; expression: string | null }
interface Rel {
  id?: string; tag: string; sha: string; released_at: string | null; source_url: string; tree_url: string;
  validated: boolean; validation_note: string | null; gaps: string[]; approval?: string;
  kubernetes_supported: { min: string | null; max: string | null; source_url: string | null } | null;
  components: Record<string, Cell | null>;
}
export interface Matrix { components: { key: string; label: string }[]; releases: Rel[]; upstream: Record<string, { version: string; source_url: string | null }> }

function Link({ href, children }: { href: string | null | undefined; children: React.ReactNode }) {
  const h = safeEvidenceUrl(href ?? null);
  return h ? <a className="evidence" href={h} target="_blank" rel="noopener noreferrer">{children}</a> : <>{children}</>;
}

export function CompatTable({ m }: { m: Matrix }) {
  const rels = m.releases;
  return (
    <div style={{ overflow: "auto" }}>
      <table>
        <thead>
          <tr>
            <th>컴포넌트</th>
            {rels.map((r) => <th key={r.tag}><Link href={r.source_url}>Kubespray {r.tag}</Link><br />
              <span className="muted"><Link href={r.tree_url}>{r.sha.slice(0, 10)}</Link></span></th>)}
            <th>Upstream 최신</th>
          </tr>
        </thead>
        <tbody>
          {m.components.map((c) => (
            <tr key={c.key}>
              <td>{c.label}</td>
              {rels.map((r) => {
                const cell = r.components[c.key];
                return <td key={r.tag}>{cell?.version ? <Link href={cell.source_url}>{cell.version}</Link>
                  : <span className="muted" title={cell?.expression ?? ""}>미확인</span>}</td>;
              })}
              <td>{m.upstream[c.key] ? <Link href={m.upstream[c.key].source_url}>{m.upstream[c.key].version}</Link> : <span className="muted">—</span>}</td>
            </tr>
          ))}
          <tr>
            <td>Kubernetes 지원 범위</td>
            {rels.map((r) => <td key={r.tag}>{r.kubernetes_supported?.min ? <Link href={r.kubernetes_supported.source_url}>
              {r.kubernetes_supported.min} ~ {r.kubernetes_supported.max}</Link> : <span className="muted">미확인</span>}</td>)}
            <td />
          </tr>
          <tr>
            <td>내부 검증</td>
            {rels.map((r) => <td key={r.tag}><span className={`tag ${r.validated ? "" : "urgent"}`}>{r.validated ? "검증 완료" : "미검증"}</span>
              {r.validation_note ? <><br /><span className="muted">{r.validation_note}</span></> : null}</td>)}
            <td />
          </tr>
        </tbody>
      </table>
    </div>
  );
}

export function CompatView({ admin = false, toast }: { admin?: boolean; toast?: (m: string) => void }) {
  const [m, setM] = useState<Matrix | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<Matrix>(admin ? "/api/v1/admin/compatibility" : "/api/v1/public/compatibility").then(setM).catch((e) => setError(errorText(e)));
  }, [admin, reload]);

  async function act(action: string, id: string, note?: string) {
    if (action === "unpublish" && !window.confirm("이 릴리스를 공개 화면에서 내립니다. 계속할까요?")) return;
    setBusy(true);
    try {
      await api(`/api/v1/admin/compatibility/${action}`, { method: "POST", body: JSON.stringify({ ids: [id], note }) });
      toast?.("반영했습니다");
      setReload((n) => n + 1);
    } catch (e) { toast?.(errorText(e)); } finally { setBusy(false); }
  }

  return (
    <div className="card">
      {error ? <p className="muted">{error}</p> : m && m.releases.length ? <CompatTable m={m} /> :
        <p className="muted">{admin ? "수집된 릴리스가 없습니다. 작업 관리에서 'Kubespray 호환성'을 수집하세요." : "공개된 호환성 정보가 없습니다."}</p>}
      {admin && m ? (
        <div className="section">
          <h2>릴리스별 공개 · 내부 검증</h2>
          <table>
            <thead><tr><th>릴리스</th><th>수집</th><th>미확인 항목</th><th>공개 상태</th><th>내부 검증</th><th>실행</th></tr></thead>
            <tbody>{m.releases.map((r) => (
              <tr key={r.tag}>
                <td>{r.tag}<br /><span className="muted">{r.sha.slice(0, 10)}</span></td>
                <td>{formatCheckedDate(r.released_at)}</td>
                <td>{r.gaps.length ? r.gaps.join(", ") : "없음"}</td>
                <td><span className={`tag ${r.approval !== "approved" ? "urgent" : ""}`}>{approvalLabel[r.approval ?? ""] ?? "—"}</span></td>
                <td>{r.validated ? `검증 완료${r.validation_note ? ` · ${r.validation_note}` : ""}` : "미검증"}</td>
                <td>
                  {r.approval !== "approved" ? <button type="button" disabled={busy} onClick={() => act("approve", r.id!)}>승인</button>
                    : <button type="button" disabled={busy} onClick={() => act("unpublish", r.id!)}>공개 취소</button>}{" "}
                  {r.validated ? <button type="button" disabled={busy} onClick={() => act("unvalidate", r.id!)}>검증 해제</button>
                    : <button type="button" disabled={busy} onClick={() => {
                      const note = window.prompt("내부 검증 내용(예: 랩 클러스터 설치·업그레이드 확인)", "") ?? undefined;
                      if (note !== undefined) act("validate", r.id!, note);
                    }}>내부 검증 표시</button>}
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      ) : null}
      <p className="muted">각 값은 해당 태그 커밋의 Kubespray 설정 파일 줄로 연결됩니다. 기본값이 모든 OS·CNI 조합의 지원을 뜻하지는 않습니다.
        템플릿 식으로 정해져 해석할 수 없는 값은 미확인으로 둡니다(추측하지 않음). 내부 검증은 운영자가 직접 표시합니다.</p>
    </div>
  );
}
