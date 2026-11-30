"use client";
// Manual entry of official EOS dates (RHEL: Red Hat terms forbid automated retrieval; Windows Server:
// not collected automatically by user decision). Saved dates are public only after approval.
// Operator opens the official 확인 페이지, reads the date, records it with the 최종 확인일.
// Server validation is authoritative (https + official host per product, no future check date).
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { phaseLabels, todayKst } from "@/lib/lifecycle";

interface MetaProduct { product: string; name: string; check_page: string; evidence_hosts: string[] }
interface Saved { result: string; approval?: string; branch: string; phase: string; end_date: string; precision: string; verified_at: string | null }

const resultLabel: Record<string, string> = { added: "새로 저장", revised: "날짜 변경(이전 기록 보존)", unchanged: "동일 — 최종 확인일만 갱신" };

export function ManualLifecycleEntry({ onSaved, toast }: { onSaved: () => void; toast: (m: string) => void }) {
  const [meta, setMeta] = useState<MetaProduct[]>([]);
  const [product, setProduct] = useState("rhel");
  const [branch, setBranch] = useState("");
  const [phase, setPhase] = useState("security");
  const [precision, setPrecision] = useState<"day" | "month">("day");
  const [endDate, setEndDate] = useState("");
  const [url, setUrl] = useState("");
  const [verifiedOn, setVerifiedOn] = useState(todayKst());
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState<Saved | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<{ products: MetaProduct[] }>("/api/v1/admin/lifecycle/manual")
      .then((m) => { setMeta(m.products); setUrl(m.products.find((p) => p.product === "rhel")?.check_page ?? ""); })
      .catch((e) => setError(errorText(e)));
  }, []);
  const cur = meta.find((m) => m.product === product);

  function pickProduct(p: string) {
    setProduct(p);
    setUrl(meta.find((m) => m.product === p)?.check_page ?? "");
  }

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const body = {
        product, branch: branch.trim(), phase, precision, evidence_url: url.trim(), verified_on: verifiedOn,
        end_date: precision === "month" ? `${endDate}-01` : endDate, support_conditions: note.trim() || undefined,
      };
      const r = await api<Saved>("/api/v1/admin/lifecycle/manual", { method: "POST", body: JSON.stringify(body) });
      setSaved(r);
      toast("공식 날짜 저장");
      onSaved();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card editor" style={{ marginBottom: 18 }}>
      <h2>공식 날짜 직접 입력</h2>
      <p className="muted">
        RHEL(Red Hat 이용약관)과 Windows Server는 자동 수집을 하지 않습니다. 아래 확인 페이지에서 날짜를 확인한 뒤 입력하세요.
        같은 값을 다시 저장하면 최종 확인일만 갱신되고, 날짜가 바뀌면 이전 기록은 보존된 채 새 기록이 추가됩니다.
      </p>
      <div className="grid g3" style={{ gap: 10 }}>
        <div>
          <label htmlFor="mProduct">제품</label>
          <select id="mProduct" value={product} onChange={(e) => pickProduct(e.target.value)}>
            {meta.map((m) => <option key={m.product} value={m.product}>{m.name}</option>)}
          </select>
        </div>
        <div><label htmlFor="mBranch">버전</label><input id="mBranch" value={branch} placeholder="예: 9" maxLength={32} onChange={(e) => setBranch(e.target.value)} /></div>
        <div>
          <label htmlFor="mPhase">지원 단계</label>
          <select id="mPhase" value={phase} onChange={(e) => setPhase(e.target.value)}>
            {Object.entries(phaseLabels).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="mPrecision">날짜 단위</label>
          <select id="mPrecision" value={precision} onChange={(e) => { setPrecision(e.target.value as "day" | "month"); setEndDate(""); }}>
            <option value="day">일</option><option value="month">월 (페이지에 월만 표시될 때)</option>
          </select>
        </div>
        <div><label htmlFor="mEnd">지원 종료일</label><input id="mEnd" type={precision === "month" ? "month" : "date"} value={endDate} onChange={(e) => setEndDate(e.target.value)} /></div>
        <div><label htmlFor="mVerified">최종 확인일</label><input id="mVerified" type="date" value={verifiedOn} max={todayKst()} onChange={(e) => setVerifiedOn(e.target.value)} /></div>
      </div>
      <label htmlFor="mUrl">확인 페이지 URL</label>
      <input id="mUrl" value={url} maxLength={2048} onChange={(e) => setUrl(e.target.value)} />
      {cur ? (
        <p className="muted">
          <a className="evidence" href={cur.check_page} target="_blank" rel="noopener noreferrer">확인 페이지 열기</a>
          {" · "}허용 주소: {cur.evidence_hosts.join(", ")}
        </p>
      ) : null}
      <label htmlFor="mNote">공급사 단계 명칭 / 비고 (선택)</label>
      <input id="mNote" value={note} maxLength={200} placeholder="예: Maintenance support" onChange={(e) => setNote(e.target.value)} />
      <button className="primary" style={{ width: "auto" }} disabled={busy || !branch.trim() || !endDate || !url.trim() || !verifiedOn} onClick={save}>
        {busy ? "저장 중…" : "공식 날짜 저장"}
      </button>
      {error ? <p className="muted" role="alert">{error}</p> : null}
      {saved ? (
        <p>
          <span className="tag">{resultLabel[saved.result] ?? saved.result}</span> {saved.branch} · {phaseLabels[saved.phase] ?? saved.phase} ·{" "}
          {saved.precision === "month" ? saved.end_date.slice(0, 7) : saved.end_date}
          {saved.approval === "pending" ? <span className="muted"> · 아래 표에서 승인하면 공개됩니다</span> : null}
        </p>
      ) : null}
    </div>
  );
}
