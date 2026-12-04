// A4 paper (mockup `.paper` markup) rendered from a report manifest. React escapes all text;
// only https links are rendered as anchors.
import { BrandBlock } from "@/components/BrandBlock";
import { safeEvidenceUrl } from "@/lib/lifecycle";
import { emptyText, IMAGE_SIZES, visibleRows, type BlockImage, type Manifest } from "@/lib/reports";

/** 회사 이미지: imageBase is the admin (draft) or public (published issue) image URL prefix. */
function Figure({ img, base }: { img: BlockImage; base: string }) {
  const size = IMAGE_SIZES[img.size] ?? IMAGE_SIZES.m;
  const cap = [img.caption, `출처: ${img.credit}`].filter(Boolean).join(" · ");
  if (!/^[0-9a-f]{64}$/.test(img.sha256)) return null;
  return (
    <figure style={{ margin: "8px 0" }}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={`${base}${img.sha256}`} alt={img.title} style={{ display: "block", maxWidth: `${size.maxW}%`, maxHeight: size.maxH, width: "auto", height: "auto", border: "1px solid #e3e5e8" }} />
      <figcaption className="muted" style={{ fontSize: 11, marginTop: 3 }}>{cap}</figcaption>
    </figure>
  );
}

export function Paper({ m, companyName, highlight, imageBase = "/api/v1/public/images/" }: { m: Manifest; companyName?: string | null; highlight?: string; imageBase?: string }) {
  const period = m.period ? `${m.period[0]} ~ ${m.period[1]}` : (m.generated_at ?? "").slice(0, 10);
  return (
    <article className="paper">
      <BrandBlock branding={companyName ? { company_name: companyName, logo_src: null } : null} />
      <div className="row"><div className="eyebrow">PLAYCE {m.kind === "security" ? "SECURITY ALERT" : "TECH WEEKLY"}</div><div className="muted">{m.issue_label}</div></div>
      <h1>{m.title}</h1>
      <div className="muted">{period}</div>
      {m.blocks.map((b) => {
        const hl = highlight === b.key ? { outline: "2px solid #c9cdd1", outlineOffset: 4 } : undefined;
        const vis = b.type === "table" ? visibleRows(b) : { rows: [], hidden: 0 };
        if (b.type === "foot") return <div key={b.key} className="foot">PLAYCE TECH INTELLIGENCE · 모든 항목은 공식 출처 링크와 함께 관리자 승인 후 게재됩니다.</div>;
        return (
          <section key={b.key} style={hl}>
            <h2>{b.heading}{b.badge ? <> <span className="tag urgent">{b.badge}</span></> : null}</h2>
            {b.type === "topic" ? <><p className="lead">{b.title || <span className="muted">(토픽 제목)</span>}</p><p>{b.summary}</p></> : null}
            {b.type === "text" ? <p>{b.text}</p> : null}
            {b.image && b.type !== "table" ? <Figure img={b.image} base={imageBase} /> : null}
            {b.type === "table" ? (
              <>
                {b.note ? <p>{b.note}</p> : null}
                {b.image ? <Figure img={b.image} base={imageBase} /> : null}
                {vis.rows.length ? (
                  <table>
                    <thead><tr>{[...(b.columns ?? []), "출처"].map((c) => <th key={c}>{c}</th>)}</tr></thead>
                    <tbody>{vis.rows.map((r, i) => {
                      const href = safeEvidenceUrl(r.source_url);
                      return <tr key={i}>{r.cells.map((c, j) => <td key={j}>{c}</td>)}
                        <td>{href ? <a className="evidence" href={href} target="_blank" rel="noopener noreferrer">{b.link_label ?? "공식 출처"}</a> : "—"}</td></tr>;
                    })}</tbody>
                  </table>
                ) : vis.hidden ? <p className="muted">{vis.hidden}건은 지면 관계로 생략했습니다.</p> : <p className="muted">{emptyText(m, b)}</p>}
                {vis.rows.length && vis.hidden ? <p className="muted" style={{ fontSize: 11 }}>외 {vis.hidden}건 생략</p> : null}
              </>
            ) : null}
          </section>
        );
      })}
    </article>
  );
}
