"use client";
// 아카이브 — mockup Archive/pubTable: 정기 및 긴급 보고서 (발행본만, 철회·정정된 것은 제외).
import Link from "next/link";
import { useEffect, useState } from "react";
import { Heading, PublicShell } from "@/components/Shell";
import { api } from "@/lib/api";
import { formatCheckedDate } from "@/lib/lifecycle";
import type { PubInfo } from "@/lib/reports";

export default function ArchivePage() {
  const [items, setItems] = useState<PubInfo[] | null>(null);
  useEffect(() => { api<{ items: PubInfo[] }>("/api/v1/public/reports").then((d) => setItems(d.items)).catch(() => setItems([])); }, []);
  return (
    <PublicShell>
      <Heading title="발행 이력" sub="정기 및 긴급 보고서 아카이브" />
      <div className="card">
        <table>
          <thead><tr><th>발행일</th><th>종류</th><th>호</th><th>제목</th><th>형식</th></tr></thead>
          <tbody>{(items ?? []).map((p) => (
            <tr key={p.slug}><td>{formatCheckedDate(p.published_at)}</td><td>{p.kind === "security" ? "긴급 보안" : "주간"}</td>
              <td>{p.issue_label}</td><td><Link href={`/weekly?issue=${p.slug}`}>{p.title}</Link></td>
              <td>HTML · MD{p.pdf ? " · PDF" : ""}</td></tr>
          ))}</tbody>
        </table>
        {items && items.length === 0 ? <p className="muted">발행된 보고서가 없습니다.</p> : null}
      </div>
    </PublicShell>
  );
}
