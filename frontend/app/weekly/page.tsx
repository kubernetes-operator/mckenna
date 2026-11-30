"use client";
// 주간 뉴스레터 (and any published issue via ?issue=slug) — mockup Weekly: A4 paper + PDF/인쇄.
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Paper } from "@/components/Paper";
import { Heading, PublicShell } from "@/components/Shell";
import { api, errorText } from "@/lib/api";
import type { Manifest, PubInfo } from "@/lib/reports";

type Detail = PubInfo & { manifest: Manifest; company_name: string | null };

function Issue() {
  const want = useSearchParams().get("issue");
  const [d, setD] = useState<Detail | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    (async () => {
      try {
        let slug = want && /^[a-z0-9-]{1,128}$/.test(want) ? want : null;
        if (!slug) {
          const list = await api<{ items: PubInfo[] }>("/api/v1/public/reports?kind=weekly");
          slug = list.items[0]?.slug ?? null;
        }
        if (!slug) { setMsg("아직 발행된 뉴스레터가 없습니다."); return; }
        setD(await api<Detail>(`/api/v1/public/reports/${slug}`));
      } catch (e) { setMsg(errorText(e)); }
    })();
  }, [want]);
  if (!d) return <p className="muted">{msg ?? "불러오는 중…"}</p>;
  const base = `/api/v1/public/reports/${d.slug}`;
  return (
    <>
      <div className="row no-print">
        <Heading title={d.kind === "security" ? "보안 리포트" : "주간 뉴스레터"} sub="A4 뉴스레터 · 표지 없이 한 장으로 제공 · 각 항목에 공식 출처" />
        <div>
          <button onClick={() => window.print()}>PDF / 인쇄</button>{" "}
          {d.pdf ? <a href={`${base}/pdf`}><button type="button">PDF 내려받기</button></a> : null}{" "}
          <a href={`${base}/md`}><button type="button">Markdown</button></a>
        </div>
      </div>
      <div className="section"><Paper m={d.manifest} companyName={d.company_name} /></div>
    </>
  );
}

export default function WeeklyPage() {
  return <PublicShell><Suspense fallback={null}><Issue /></Suspense></PublicShell>;
}
