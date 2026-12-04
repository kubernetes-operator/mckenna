"use client";
// Report Studio — mockup studio(): 좌측 블록 목록 · 중앙 A4 미리보기 · 우측 블록 속성.
// Facts (versions, dates, IDs) come from approved data and are locked; editors change wording,
// row selection and order. Save = new revision; restore copies an old one. Publisher approves + publishes.
import { useCallback, useEffect, useState } from "react";
import { Paper } from "@/components/Paper";
import { AdminShell } from "@/components/Shell";
import { useToast } from "@/components/Toast";
import { api, errorText } from "@/lib/api";
import { formatRunTime } from "@/lib/jobs";
import { editsFrom, IMAGE_SIZES, moveBlock, statusLabel, SUMMARY_MAX, SUMMARY_MIN, type BlockImage, type CompanyImage, type Manifest, type ReportView } from "@/lib/reports";
import type { AdvisoryRow } from "@/lib/security";

interface Suggestion { status: string; output: Record<string, string> | null; problems: string[]; provider: string; model: string; apply_to: string; block: string }

interface Item { id: string; kind: string; issue_key: string; title: string; revision_no: number; status: string; created_at: string | null }

export default function ReportStudio() {
  const [items, setItems] = useState<Item[]>([]);
  const [rep, setRep] = useState<ReportView | null>(null);
  const [work, setWork] = useState<Manifest | null>(null);
  const [sel, setSel] = useState<string>("topic");
  const [busy, setBusy] = useState(false);
  const [advs, setAdvs] = useState<AdvisoryRow[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [toastNode, toast] = useToast();
  const [sug, setSug] = useState<Suggestion | null>(null);
  const [aiCfg, setAiCfg] = useState<{ provider: string; model: string; configured: boolean } | null>(null);
  useEffect(() => { api<{ provider: string; model: string; configured: boolean }>("/api/v1/admin/ai/status").then(setAiCfg).catch(() => setAiCfg(null)); }, []);
  const [images, setImages] = useState<CompanyImage[]>([]);
  const [upFile, setUpFile] = useState<File | null>(null);
  const [upTitle, setUpTitle] = useState("");
  const [upCredit, setUpCredit] = useState("");
  const [a4, setA4] = useState<{ revision_no: number; pages: number | null } | null>(null);
  const loadImages = useCallback(() => { api<{ items: CompanyImage[] }>("/api/v1/admin/company-images").then((d) => setImages(d.items)).catch(() => setImages([])); }, []);
  useEffect(loadImages, [loadImages]);

  function attach(img: CompanyImage | null, patch: Partial<BlockImage> = {}) {
    const cur = work?.blocks.find((b) => b.key === sel)?.image;
    setBlock({ image: img ? { sha256: img.sha256, title: img.title, credit: img.credit, width: img.width, height: img.height,
      size: cur?.size ?? "m", caption: cur?.caption ?? "", ...patch } : undefined });
  }
  async function uploadImage() {
    if (!upFile) return;
    const fd = new FormData();
    fd.append("file", upFile);
    fd.append("title", upTitle);
    fd.append("credit", upCredit);
    setBusy(true);
    try {
      const img = await api<CompanyImage>("/api/v1/admin/company-images", { method: "POST", body: fd });
      loadImages();
      attach(img);
      setUpFile(null); setUpTitle(""); setUpCredit("");
      toast("회사 이미지를 올리고 선택한 블록에 넣었습니다. '초안 저장'을 누르세요.");
    } catch (e) { toast(errorText(e)); } finally { setBusy(false); }
  }
  async function fitA4() {
    if (!rep) return;
    setBusy(true);
    try {
      const r = await api<{ pages: number; ok: boolean; limits: Record<string, number | null> }>(`/api/v1/admin/reports/${rep.id}/a4-fit`, { method: "POST" });
      setWork((m) => m && { ...m, blocks: m.blocks.map((b) => (b.key in r.limits ? { ...b, limit: r.limits[b.key] } : b)) });
      const cut = Object.entries(r.limits).filter(([, v]) => v !== null).map(([k, v]) => `${work?.blocks.find((b) => b.key === k)?.heading ?? k} ${v}건`);
      toast(r.ok ? (cut.length ? `A4 한 장에 맞게 표시 개수를 줄였습니다(${cut.join(", ")}). 확인 후 '초안 저장'을 누르세요.` : "줄이지 않아도 A4 한 장에 들어갑니다.")
        : `표를 모두 줄여도 ${r.pages}쪽입니다. 이미지·문구를 줄이세요.`);
    } catch (e) { toast(errorText(e)); } finally { setBusy(false); }
  }
  async function checkA4() {
    if (!rep) return;
    setBusy(true);
    try {
      const r = await api<{ pages: number | null; ok: boolean | null; revision_no: number }>(`/api/v1/admin/reports/${rep.id}/a4-check`, { method: "POST" });
      setA4(r);
      toast(r.pages === null ? "이 서버에는 PDF 렌더러가 없어 쪽수를 확인할 수 없습니다." : r.ok ? "A4 한 장에 들어갑니다." : `A4 ${r.pages}쪽입니다. 표 항목이나 이미지 크기를 줄이세요.`);
    } catch (e) { toast(errorText(e)); } finally { setBusy(false); }
  }

  async function aiSuggest() {
    if (!rep) return;
    setBusy(true);
    setSug(null);
    try {
      const r = await api<Omit<Suggestion, "block">>(`/api/v1/admin/reports/${rep.id}/ai-suggest`, { method: "POST", body: JSON.stringify({ block_key: sel }) });
      setSug({ ...r, block: sel });
    } catch (e) { toast(errorText(e)); } finally { setBusy(false); }
  }
  function applySuggestion() {
    if (!sug?.output || sug.status !== "ok") return;
    const o = sug.output;
    setWork((m) => m && { ...m, blocks: m.blocks.map((b) => (b.key !== sug.block ? b : sug.apply_to === "topic"
      ? { ...b, title: o.title, summary: o.summary } : { ...b, [sug.apply_to]: o.text })) });
    setSug(null);
    toast("제안을 적용했습니다. 확인 후 '초안 저장'을 누르세요.");
  }

  const loadList = useCallback(() => { api<{ items: Item[] }>("/api/v1/admin/reports").then((d) => setItems(d.items)).catch((e) => toast(errorText(e))); }, [toast]);
  useEffect(loadList, [loadList]);
  const open = (r: ReportView) => { setRep(r); setWork(structuredClone(r.manifest)); };

  async function call(path: string, method: string, body?: unknown, done?: string) {
    setBusy(true);
    try {
      const r = await api<ReportView>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
      open(r);
      loadList();
      if (done) toast(done);
    } catch (e) { toast(errorText(e)); } finally { setBusy(false); }
  }

  const dirty = rep && work && JSON.stringify(work) !== JSON.stringify(rep.manifest);
  const block = work?.blocks.find((b) => b.key === sel);
  const setBlock = (patch: Record<string, unknown>) => setWork((m) => m && { ...m, blocks: m.blocks.map((b) => (b.key === sel ? { ...b, ...patch } : b)) });

  return (
    <AdminShell>
      <div className="row no-print">
        <div><div className="eyebrow">REPORT STUDIO / {rep ? (statusLabel[rep.status] ?? rep.status).toUpperCase() : "LIST"}</div><h1>뉴스레터 편집</h1></div>
        <div>
          <button disabled={busy} onClick={() => call("/api/v1/admin/reports", "POST", { kind: "weekly" }, "주간 초안을 만들었습니다")}>주간 초안 생성</button>{" "}
          <button disabled={busy} onClick={() => api<{ items: AdvisoryRow[] }>("/api/v1/admin/security?state=all").then((d) => setAdvs(d.items.filter((a) => a.approval === "approved"))).catch((e) => toast(errorText(e)))}>보안 리포트 생성</button>
        </div>
      </div>

      {advs ? (
        <div className="card section no-print">
          <h2>보안 리포트에 넣을 권고 (공개 승인된 권고만)</h2>
          {advs.length === 0 ? <p className="muted">승인된 보안 권고가 없습니다. 보안 권고 화면에서 먼저 승인하세요.</p> : (
            <table><tbody>{advs.slice(0, 30).map((a) => (
              <tr key={a.id}><td><input type="checkbox" style={{ width: "auto" }} checked={picked.has(a.id!)} onChange={() => setPicked((s) => { const n = new Set(s); if (n.has(a.id!)) n.delete(a.id!); else n.add(a.id!); return n; })} /></td>
                <td>{a.priority}</td><td>{a.advisory_id}</td><td>{a.title}</td></tr>
            ))}</tbody></table>
          )}
          <button className="primary" style={{ width: "auto" }} disabled={busy || !picked.size}
            onClick={() => { call("/api/v1/admin/reports", "POST", { kind: "security", advisory_ids: [...picked] }, "보안 리포트 초안을 만들었습니다"); setAdvs(null); setPicked(new Set()); }}>
            선택한 {picked.size}건으로 초안 생성</button>{" "}<button onClick={() => setAdvs(null)}>닫기</button>
        </div>
      ) : null}

      {!rep || !work ? (
        <div className="card section">
          <h2>리포트</h2>
          <table>
            <thead><tr><th>호</th><th>종류</th><th>제목</th><th>수정본</th><th>상태</th><th>생성</th></tr></thead>
            <tbody>{items.map((it) => (
              <tr key={it.id} style={{ cursor: "pointer" }} onClick={() => api<ReportView>(`/api/v1/admin/reports/${it.id}`).then(open).catch((e) => toast(errorText(e)))}>
                <td><a href="#" onClick={(e) => e.preventDefault()}>{it.issue_key}</a></td><td>{it.kind === "security" ? "보안" : "주간"}</td><td>{it.title}</td>
                <td>{it.revision_no}</td><td><span className="tag">{statusLabel[it.status] ?? it.status}</span></td><td>{formatRunTime(it.created_at)}</td></tr>
            ))}</tbody>
          </table>
          {items.length === 0 ? <p className="muted">아직 리포트가 없습니다. 위에서 초안을 생성하세요. 초안은 승인된 데이터(버전·보안·EOS)로만 만들어집니다.</p> : null}
        </div>
      ) : (
        <>
          <div className="row no-print section">
            <div><button onClick={() => { setRep(null); setWork(null); }}>← 목록</button> <b>{rep.issue_key}</b> · 수정본 {rep.revision_no} · <span className="tag">{statusLabel[rep.status] ?? rep.status}</span>{dirty ? <span className="tag urgent"> 저장 안 됨</span> : null}</div>
            <div>
              <button disabled={busy || !dirty} onClick={() => call(`/api/v1/admin/reports/${rep.id}/draft`, "PATCH", { base_revision_no: rep.revision_no, edits: editsFrom(work) }, "초안을 저장했습니다")}>초안 저장</button>{" "}
              <a href={`/api/v1/admin/reports/${rep.id}/preview.html`} target="_blank" rel="noopener noreferrer"><button type="button">HTML 미리보기</button></a>{" "}
              <button disabled={busy || !!dirty} title="저장된 최신 수정본을 발행과 같은 방식으로 PDF로 만들어 쪽수를 셉니다" onClick={checkA4}>
                A4 확인{a4 && a4.revision_no === rep.revision_no && a4.pages !== null ? ` (${a4.pages}쪽)` : ""}</button>{" "}
              <button disabled={busy || !!dirty} title="표마다 보일 개수를 줄여 A4 한 장에 맞춥니다(저장 전 확인 가능)" onClick={fitA4}>A4에 맞추기</button>{" "}
              <button onClick={() => window.print()}>PDF / 인쇄</button>{" "}
              <button disabled={busy || !!dirty || rep.status !== "draft" || rep.problems.blocking.length > 0} onClick={() => call(`/api/v1/admin/reports/${rep.id}/approve`, "POST", { revision_no: rep.revision_no }, "승인했습니다")}>승인</button>{" "}
              <button className="primary" disabled={busy || rep.status !== "approved"} onClick={() => { if (window.confirm("이 수정본을 공개 발행합니다. 계속할까요?")) call(`/api/v1/admin/reports/${rep.id}/publish`, "POST", { revision_no: rep.revision_no }, "발행했습니다"); }}>발행</button>
            </div>
          </div>
          {rep.problems.blocking.length || rep.problems.warnings.length ? (
            <div className="card no-print" style={{ marginTop: 12 }}>
              {rep.problems.blocking.map((p) => <div key={p}><span className="tag urgent">필수</span> {p}</div>)}
              {rep.problems.warnings.map((p) => <div key={p} className="muted">· {p}</div>)}
            </div>
          ) : null}
          <div className="studio section">
            <div className="card editor no-print">
              <h3>콘텐츠 블록</h3>
              {work.blocks.filter((b) => b.type !== "foot").map((b) => (
                <div key={b.key} style={{ display: "flex", gap: 4 }}>
                  <button style={{ fontWeight: sel === b.key ? "bold" : undefined }} onClick={() => setSel(b.key)}>{b.heading}</button>
                  <button aria-label="위로" style={{ width: 34 }} onClick={() => setWork(moveBlock(work, b.key, -1))}>↑</button>
                  <button aria-label="아래로" style={{ width: 34 }} onClick={() => setWork(moveBlock(work, b.key, 1))}>↓</button>
                </div>
              ))}
            </div>
            <div><Paper m={work} highlight={sel} imageBase="/api/v1/admin/company-images/" /></div>
            <div className="card editor no-print">
              <h3>블록 속성</h3>
              <label>리포트 제목</label>
              <input value={work.title} maxLength={120} onChange={(e) => setWork({ ...work, title: e.target.value })} />
              {block?.type === "topic" ? (
                <>
                  {block.auto ? <div className="muted" style={{ marginTop: 8 }}><span className="tag">자동 작성</span> 승인된 사실로 만든 문장입니다. 검토 후 고쳐 쓰세요.</div> : null}
                  <label>토픽 제목</label>
                  <input id="tTitle" value={block.title ?? ""} maxLength={200} onChange={(e) => setBlock({ title: e.target.value })} />
                  <label>{work.kind === "weekly" ? "100자평" : "요약"}</label>
                  <textarea id="tSummary" value={block.summary ?? ""} maxLength={200} onChange={(e) => setBlock({ summary: e.target.value })} />
                  {work.kind === "weekly" ? <div className="muted">{(block.summary ?? "").length}자 (권장 {SUMMARY_MIN}~{SUMMARY_MAX}자, 공백 포함)</div> : null}
                </>
              ) : null}
              {block?.type === "text" ? <><label>본문</label><textarea value={block.text ?? ""} maxLength={600} onChange={(e) => setBlock({ text: e.target.value })} /></> : null}
              {block?.type === "table" ? (
                <>
                  <label>설명 문단 (선택)</label>
                  <textarea value={block.note ?? ""} maxLength={600} onChange={(e) => setBlock({ note: e.target.value })} />
                  <label>표시 개수 (넘치는 항목은 "외 N건 생략")</label>
                  <select aria-label="표시 개수" value={typeof block.limit === "number" ? String(block.limit) : ""}
                    onChange={(e) => setBlock({ limit: e.target.value === "" ? null : Number(e.target.value) })}>
                    <option value="">전체 ({(block.rows ?? []).filter((r) => r.include).length}건)</option>
                    {Array.from({ length: Math.min(30, (block.rows ?? []).length) + 1 }, (_, n) => n).map((n) => <option key={n} value={n}>{n}건</option>)}
                  </select>
                  <label>표에 넣을 항목 (위에서부터 표시 · 값은 승인된 데이터 그대로)</label>
                  {(() => { let shown = 0; return (block.rows ?? []).map((r, i) => {
                    const cut = r.include && typeof block.limit === "number" && shown++ >= block.limit;
                    return (
                      <label key={i} style={{ display: "flex", gap: 6, margin: "4px 0", opacity: cut ? 0.5 : 1 }}>
                        <input type="checkbox" style={{ width: "auto" }} checked={r.include}
                          onChange={() => setBlock({ rows: (block.rows ?? []).map((x, j) => (j === i ? { ...x, include: !x.include } : x)) })} />
                        {r.cells.slice(0, 3).join(" · ")}{cut ? " (생략됨)" : ""}
                      </label>
                    );
                  }); })()}
                  {(block.rows ?? []).length === 0 ? <p className="muted">이 기간에 승인된 항목이 없습니다.</p> : null}
                </>
              ) : null}
              {block && block.type !== "foot" ? (
                <div className="line">
                  <h3>회사 이미지</h3>
                  <div className="muted">이 블록에 그림 한 장(아키텍처 그림·화면 캡처 등)을 넣습니다. 그림 아래에 출처가 표시됩니다.</div>
                  <label>이미지 선택</label>
                  <select aria-label="회사 이미지 선택" value={block.image?.sha256 ?? ""} onChange={(e) => attach(images.find((i) => i.sha256 === e.target.value) ?? null)}>
                    <option value="">(없음)</option>
                    {images.map((i) => <option key={i.sha256} value={i.sha256}>{i.title} · {i.width}×{i.height}</option>)}
                  </select>
                  {block.image ? (
                    <>
                      <label>크기</label>
                      <div style={{ display: "flex", gap: 4 }}>
                        {(Object.keys(IMAGE_SIZES) as BlockImage["size"][]).map((k) => (
                          <button key={k} type="button" style={{ fontWeight: block.image?.size === k ? "bold" : undefined, textAlign: "center" }}
                            onClick={() => setBlock({ image: { ...block.image!, size: k } })}>{IMAGE_SIZES[k].label}</button>
                        ))}
                      </div>
                      <label>설명 (선택)</label>
                      <input aria-label="이미지 설명" value={block.image.caption ?? ""} maxLength={120} onChange={(e) => setBlock({ image: { ...block.image!, caption: e.target.value } })} />
                      <div className="muted">출처: {block.image.credit}</div>
                    </>
                  ) : null}
                  <label>새 이미지 올리기 (PNG·JPEG·WebP, 5MB 이하)</label>
                  <input aria-label="이미지 파일" type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => setUpFile(e.target.files?.[0] ?? null)} />
                  <label>이미지 이름</label>
                  <input aria-label="이미지 이름" value={upTitle} maxLength={80} onChange={(e) => setUpTitle(e.target.value)} placeholder="예: 클러스터 구성도" />
                  <label>출처·권리 표기 (필수)</label>
                  <input aria-label="출처·권리 표기" value={upCredit} maxLength={200} onChange={(e) => setUpCredit(e.target.value)} placeholder="예: 자체 제작 / Kubernetes 문서(CC BY 4.0)" />
                  <button type="button" disabled={busy || !upFile || !upTitle.trim() || !upCredit.trim()} onClick={uploadImage}>올리고 이 블록에 넣기</button>
                </div>
              ) : null}
              <div className="line">
                <h3>수정본</h3>
                {rep.revisions.slice(0, 8).map((r) => (
                  <div key={r.revision_no} className="muted">#{r.revision_no} {statusLabel[r.status] ?? r.status} · {r.author} · {r.note}
                    {r.revision_no !== rep.revision_no ? <> <a href="#" onClick={(e) => { e.preventDefault(); call(`/api/v1/admin/reports/${rep.id}/restore`, "POST", { revision_no: r.revision_no }, `수정본 ${r.revision_no}을 복원했습니다`); }}>복원</a></> : null}</div>
                ))}
              </div>
              <div className="line">
                <h3>AI 초안 제안</h3>
                <div className="muted">{aiCfg ? (aiCfg.provider === "mock" ? "시험 모드(mock): AI 없이 사실로 만든 예시 문장" : `${aiCfg.model}${aiCfg.configured ? "" : " · API 키 미설정"}`) : "—"}</div>
                <button disabled={busy || !block || block.type === "foot"} onClick={aiSuggest}>선택 블록 AI 재생성</button>
                {dirty ? <div className="muted">저장된 수정본을 기준으로 제안합니다(먼저 저장 권장).</div> : null}
                {sug ? (
                  <div style={{ marginTop: 8 }}>
                    <span className={`tag ${sug.status === "ok" ? "" : "urgent"}`}>{sug.status === "ok" ? "검증 통과" : sug.status === "rejected" ? "검증 실패" : sug.status === "refused" ? "거절됨" : "오류"}</span>
                    {sug.output ? Object.entries(sug.output).map(([k, v]) => <p key={k} style={{ margin: "6px 0" }}><b>{k === "title" ? "제목" : k === "summary" ? "100자평" : "본문"}</b> {v}{k === "summary" ? <span className="muted"> ({v.length}자)</span> : null}</p>) : null}
                    {sug.problems.map((p) => <div key={p} className="muted">· {p}</div>)}
                    {sug.status === "ok" ? <button className="primary" style={{ width: "auto" }} onClick={applySuggestion}>적용</button> : null}
                  </div>
                ) : null}
                <div className="muted">입력은 이 리포트의 승인된 사실뿐이며, 사실에 없는 버전·날짜·ID가 나오면 거부합니다. 제안은 적용 후 저장·승인을 거쳐야 발행됩니다.</div>
              </div>
            </div>
          </div>
        </>
      )}
      {toastNode}
    </AdminShell>
  );
}
