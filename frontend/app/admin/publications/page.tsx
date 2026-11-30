"use client";
// 발행 이력 — mockup pubTable: 정기·긴급 보고서 아카이브, 정정/철회, 공개 링크.
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { AdminShell, Heading } from "@/components/Shell";
import { useToast } from "@/components/Toast";
import { api, errorText } from "@/lib/api";
import { formatRunTime } from "@/lib/jobs";
import type { PubInfo } from "@/lib/reports";

export default function Publications() {
  const [items, setItems] = useState<PubInfo[]>([]);
  const [toastNode, toast] = useToast();
  const load = useCallback(() => { api<{ items: PubInfo[] }>("/api/v1/admin/publications").then((d) => setItems(d.items)).catch((e) => toast(errorText(e))); }, [toast]);
  useEffect(load, [load]);
  async function withdraw(p: PubInfo) {
    if (!window.confirm(`${p.slug} 발행을 철회합니다. 공개 화면에서 내려갑니다(기록은 보존). 계속할까요?`)) return;
    try { await api(`/api/v1/admin/publications/${p.id}/withdraw`, { method: "POST" }); toast("철회했습니다"); load(); } catch (e) { toast(errorText(e)); }
  }
  return (
    <AdminShell>
      <Heading title="발행 이력" sub="정기 및 긴급 보고서 아카이브 · 정정 발행 · 철회" />
      <div className="card">
        <table>
          <thead><tr><th>발행</th><th>종류</th><th>제목</th><th>수정본</th><th>발행자</th><th>형식</th><th>상태</th><th>실행</th></tr></thead>
          <tbody>{items.map((p) => (
            <tr key={p.id}>
              <td>{formatRunTime(p.published_at)}<br /><span className="muted">{p.slug}</span></td>
              <td>{p.kind === "security" ? "보안" : "주간"}</td><td>{p.title}<br /><span className="muted">{p.issue_label}</span></td>
              <td>#{p.revision_no}</td><td>{p.published_by}</td>
              <td>HTML · MD{p.pdf ? ` · PDF(${p.pdf_pages}쪽)` : <span className="muted"> · PDF 없음</span>}</td>
              <td><span className={`tag ${p.withdrawn ? "urgent" : ""}`}>{p.withdrawn ? "철회/정정됨" : "공개 중"}</span></td>
              <td>{!p.withdrawn ? <><Link href={`/weekly?issue=${p.slug}`}>공개 화면</Link> · <a href="#" onClick={(e) => { e.preventDefault(); withdraw(p); }}>철회</a></> : "—"}</td>
            </tr>
          ))}</tbody>
        </table>
        {items.length === 0 ? <p className="muted">발행 기록이 없습니다. 리포트 편집에서 승인 후 발행하세요.</p> : null}
        <p className="muted">메일 발송은 메일 발송 화면에서 발행본을 골라 진행합니다(기본: 모의 발송). 실제 발송은 별도 승인 후 사용합니다.</p>
      </div>
      {toastNode}
    </AdminShell>
  );
}
