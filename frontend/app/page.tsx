"use client";
// 공개 홈 — mockup home(): hero · 4 metric cards · latest issue + Security Watch · 최근 버전 변경.
// All numbers come from published (approved) data; nothing here is DEMO.
import Link from "next/link";
import { useEffect, useState } from "react";
import { PublicShell } from "@/components/Shell";
import { api } from "@/lib/api";
import { formatCheckedDate, safeEvidenceUrl } from "@/lib/lifecycle";
import type { PubInfo } from "@/lib/reports";
import { priorityLabel } from "@/lib/security";

interface Home {
  metrics: { tracked_products: number; version_changes_7d: number; urgent_advisories: number; eos_within_90d: number };
  latest_issue: PubInfo | null;
  security_watch: { advisory_id: string; title: string; priority: string; product_slug: string | null; source_url: string }[];
  recent_versions: { product: string; version: string; released_at: string | null; source_url: string | null }[];
}

export default function HomePage() {
  const [h, setH] = useState<Home | null>(null);
  useEffect(() => { api<Home>("/api/v1/public/home").then(setH).catch(() => setH(null)); }, []);
  const v = (n: number | undefined) => (n === undefined ? "—" : String(n));
  const m = h?.metrics;
  return (
    <PublicShell>
      <div className="hero">
        <div className="eyebrow">WEEKLY TECHNOLOGY BRIEFING / {new Date().getFullYear()}</div>
        <h1>기술의 변화에서<br />운영의 방향을 찾다.</h1>
        <p className="muted">Kubernetes, Cloud Infrastructure, OpenStack, GPU 및 보안 정보를 공식 출처 기반으로 정리하는 기술 인텔리전스 포털입니다.</p>
        <Link href="/weekly"><button className="primary">최신 뉴스레터 읽기</button></Link> <Link href="/security"><button>보안 권고 확인</button></Link>
      </div>
      <div className="grid g4 section">
        <div className="card"><div className="muted">추적 제품</div><div className="metric">{v(m?.tracked_products)}</div><div className="muted">공개 승인된 버전·EOS 기준</div></div>
        <div className="card"><div className="muted">이번 주 버전 변경</div><div className="metric">{v(m?.version_changes_7d)}</div><div className="muted">최근 7일 신규 안정판</div></div>
        <div className="card"><div className="muted">긴급 보안 권고</div><div className="metric">{v(m?.urgent_advisories)}</div><div className="muted">P0 실제 악용 · P1 Critical</div></div>
        <div className="card"><div className="muted">90일 이내 EOS</div><div className="metric">{v(m?.eos_within_90d)}</div><div className="muted">전환 계획 대상</div></div>
      </div>
      <div className="grid split section">
        <div className="card">
          {h?.latest_issue ? (
            <>
              <div className="eyebrow">LATEST ISSUE / {h.latest_issue.issue_label}</div>
              <h2 style={{ fontSize: 26, marginTop: 12 }}>{h.latest_issue.title}</h2>
              <p className="muted">{h.latest_issue.period ? `${h.latest_issue.period[0]} ~ ${h.latest_issue.period[1]}` : ""} · 발행 {formatCheckedDate(h.latest_issue.published_at)}</p>
              <div className="line muted">Kubernetes · Components · Security · EOS</div>
              <Link href={`/weekly?issue=${h.latest_issue.slug}`}><button className="primary">뉴스레터 전문</button></Link>
            </>
          ) : <><div className="eyebrow">LATEST ISSUE</div><p className="muted">아직 발행된 뉴스레터가 없습니다.</p></>}
        </div>
        <div className="card">
          <h2>Security Watch</h2>
          {(h?.security_watch ?? []).map((a) => {
            const href = safeEvidenceUrl(a.source_url);
            return <div className="line" key={a.advisory_id}><span className="tag urgent">{priorityLabel[a.priority] ?? a.priority}</span>
              <h3>{a.title}</h3><span className="muted">{a.advisory_id} · {a.product_slug}{href ? <> · <a className="evidence" href={href} target="_blank" rel="noopener noreferrer">공식 권고</a></> : null}</span></div>;
          })}
          {h && h.security_watch.length === 0 ? <p className="muted">공개된 긴급 보안 권고가 없습니다.</p> : null}
          <Link href="/security"><button>보안 리포트 열람</button></Link>
        </div>
      </div>
      <div className="card section">
        <div className="row"><h2>최근 버전 변경</h2><Link href="/versions"><button>전체 버전 보기</button></Link></div>
        <table>
          <thead><tr><th>제품</th><th>버전</th><th>릴리스일</th><th>공식 출처</th></tr></thead>
          <tbody>{(h?.recent_versions ?? []).map((r) => {
            const href = safeEvidenceUrl(r.source_url);
            return <tr key={`${r.product}-${r.version}`}><td>{r.product}</td><td>{r.version}</td><td>{formatCheckedDate(r.released_at)}</td>
              <td>{href ? <a className="evidence" href={href} target="_blank" rel="noopener noreferrer">릴리스 페이지</a> : "—"}</td></tr>;
          })}</tbody>
        </table>
        {h && h.recent_versions.length === 0 ? <p className="muted">최근 7일 동안 공개된 신규 버전이 없습니다.</p> : null}
      </div>
    </PublicShell>
  );
}
