// A4 paper (mockup `.paper` markup) rendered from a report manifest. React escapes all text;
// only https links are rendered as anchors.
import { BrandBlock } from "@/components/BrandBlock";
import { safeEvidenceUrl } from "@/lib/lifecycle";
import type { Manifest } from "@/lib/reports";

export function Paper({ m, companyName, highlight }: { m: Manifest; companyName?: string | null; highlight?: string }) {
  const period = m.period ? `${m.period[0]} ~ ${m.period[1]}` : (m.generated_at ?? "").slice(0, 10);
  return (
    <article className="paper">
      <BrandBlock branding={companyName ? { company_name: companyName, logo_src: null } : null} />
      <div className="row"><div className="eyebrow">PLAYCE {m.kind === "security" ? "SECURITY ALERT" : "TECH WEEKLY"}</div><div className="muted">{m.issue_label}</div></div>
      <h1>{m.title}</h1>
      <div className="muted">{period}</div>
      {m.blocks.map((b) => {
        const hl = highlight === b.key ? { outline: "2px solid #c9cdd1", outlineOffset: 4 } : undefined;
        if (b.type === "foot") return <div key={b.key} className="foot">PLAYCE TECH INTELLIGENCE · 모든 항목은 공식 출처 링크와 함께 관리자 승인 후 게재됩니다.</div>;
        return (
          <section key={b.key} style={hl}>
            <h2>{b.heading}{b.badge ? <> <span className="tag urgent">{b.badge}</span></> : null}</h2>
            {b.type === "topic" ? <><p className="lead">{b.title || <span className="muted">(토픽 제목)</span>}</p><p>{b.summary}</p></> : null}
            {b.type === "text" ? <p>{b.text}</p> : null}
            {b.type === "table" ? (
              <>
                {b.note ? <p>{b.note}</p> : null}
                {(b.rows ?? []).some((r) => r.include) ? (
                  <table>
                    <thead><tr>{[...(b.columns ?? []), "출처"].map((c) => <th key={c}>{c}</th>)}</tr></thead>
                    <tbody>{(b.rows ?? []).filter((r) => r.include).map((r, i) => {
                      const href = safeEvidenceUrl(r.source_url);
                      return <tr key={i}>{r.cells.map((c, j) => <td key={j}>{c}</td>)}
                        <td>{href ? <a className="evidence" href={href} target="_blank" rel="noopener noreferrer">{b.link_label ?? "공식 출처"}</a> : "—"}</td></tr>;
                    })}</tbody>
                  </table>
                ) : <p className="muted">해당 기간에 승인된 항목이 없습니다.</p>}
              </>
            ) : null}
          </section>
        );
      })}
    </article>
  );
}
