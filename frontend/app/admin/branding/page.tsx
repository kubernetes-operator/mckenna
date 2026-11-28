"use client";
// v0.3 mockup branding(): 회사명/로고 선택 입력 + 발행 헤더 미리보기. Server-side validation is authoritative.
import { useEffect, useState } from "react";
import { BrandBlock } from "@/components/BrandBlock";
import { AdminShell, Heading } from "@/components/Shell";
import { useToast } from "@/components/Toast";
import { api, errorText } from "@/lib/api";

interface BrandingView {
  revision_id: string | null;
  company_name: string | null;
  has_logo: boolean;
  logo_sha256: string | null;
  show_on_portal: boolean;
  uses_default_header: boolean;
}

const ACCEPT = ["image/png", "image/jpeg", "image/webp"];
const MAX = 2 * 1024 * 1024;

export default function BrandingPage() {
  const [view, setView] = useState<BrandingView | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [toastNode, toast] = useToast();

  const apply = (v: BrandingView) => { setView(v); setName(v.company_name ?? ""); setError(null); };

  useEffect(() => {
    api<BrandingView>("/api/v1/admin/branding").then(apply).catch((e) => setError(errorText(e)));
  }, []);

  async function save() {
    try {
      const body = name.trim() ? { company_name: name.trim() } : { clear_company_name: true };
      apply(await api<BrandingView>("/api/v1/admin/branding", { method: "PATCH", body: JSON.stringify(body) }));
      toast("저장됨 · 이후 신규 발행본부터 적용");
    } catch (e) { toast(errorText(e)); }
  }

  async function upload(el: HTMLInputElement) {
    const f = el.files?.[0];
    if (!f) return;
    if (!ACCEPT.includes(f.type) || f.size > MAX) { toast("2MB 이하 PNG / JPEG / WebP 이미지 필요"); el.value = ""; return; }
    const fd = new FormData();
    fd.append("file", f);
    try {
      apply(await api<BrandingView>("/api/v1/admin/branding/logo", { method: "POST", body: fd }));
      toast("로고 저장됨 · 이후 신규 발행본부터 적용");
    } catch (e) { toast(errorText(e)); }
    el.value = "";
  }

  async function reset() {
    try {
      apply(await api<BrandingView>("/api/v1/admin/branding", {
        method: "PATCH", body: JSON.stringify({ clear_company_name: true, clear_logo: true }) }));
      toast("회사 정보 초기화 · 기존 발행 형태로 발행");
    } catch (e) { toast(errorText(e)); }
  }

  async function removeLogo() {
    try {
      apply(await api<BrandingView>("/api/v1/admin/branding", { method: "PATCH", body: JSON.stringify({ clear_logo: true }) }));
      toast("로고 삭제 · 과거 발행본은 변경되지 않음");
    } catch (e) { toast(errorText(e)); }
  }

  const preview = view && !view.uses_default_header
    ? { company_name: view.company_name, logo_src: view.has_logo ? `/api/v1/admin/branding/logo?v=${view.logo_sha256}` : null }
    : null;

  return (
    <AdminShell>
      <Heading title="회사 정보" sub="선택 사항 · 미입력 시 기존 발행 형태 유지" />
      {error ? <p className="muted">{error}</p> : null}
      <div className="grid split">
        <div className="card editor">
          <label htmlFor="companyInput">회사명</label>
          <input id="companyInput" value={name} maxLength={120} placeholder="회사명 (선택)" onChange={(e) => setName(e.target.value)} />
          <label htmlFor="logoInput">회사 로고 (PNG / JPEG / WebP)</label>
          <input id="logoInput" type="file" accept={ACCEPT.join(",")} onChange={(e) => upload(e.currentTarget)} />
          <button onClick={save}>적용</button>
          {view?.has_logo ? <button onClick={removeLogo}>로고 삭제</button> : null}
          <button onClick={reset}>회사 정보 초기화</button>
          <p className="muted">변경 사항은 신규 발행본에만 적용됩니다. 이미 발행된 뉴스레터·보안 리포트는 발행 당시 회사 정보를 유지합니다.</p>
        </div>
        <div className="card">
          <h2>발행 헤더 미리보기</h2>
          <BrandBlock branding={preview} />
          <h2>PLAYCE TECH WEEKLY</h2>
          <p className="muted">주간 뉴스레터 및 보안 리포트 공통 적용</p>
        </div>
      </div>
      {toastNode}
    </AdminShell>
  );
}
