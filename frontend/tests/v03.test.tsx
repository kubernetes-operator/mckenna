import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { BrandBlock } from "@/components/BrandBlock";
import { LifecycleTable } from "@/components/LifecycleView";
import { lifecycleQuery, pendingIds, safeEvidenceUrl, statusOptions, type LifeRow } from "@/lib/lifecycle";
import { summarizeCounts } from "@/lib/mail";
import { adminHref, adminMenus, adminMenusV02, labels, publicMenus } from "@/lib/menus";

const mock = (v: string) => readFileSync(new URL(`../../mockups/playce-tech-intelligence-${v}.html`, import.meta.url), "utf8");

describe("v0.2 approved navigation is preserved", () => {
  it("public menus match the mockup", () => {
    expect(mock("v0.3")).toContain(`const publicMenus=${JSON.stringify(publicMenus).replace(/"/g, "'")}`);
  });
  it("admin menus = v0.2 order + Branding, Mail appended", () => {
    expect(mock("v0.2")).toContain(`adminMenus=${JSON.stringify(adminMenusV02).replace(/"/g, "'")}`);
    expect(adminMenus.slice(0, adminMenusV02.length)).toEqual([...adminMenusV02]);
    expect(adminMenus.slice(adminMenusV02.length)).toEqual(["Branding", "Mail"]);
    expect([labels.Branding, labels.Mail]).toEqual(["회사 정보", "메일 발송"]);
    expect(adminHref("Report Studio")).toBe("/admin/report-studio");
  });
  it("global CSS is the mockup CSS verbatim", () => {
    const css = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
    const mockCss = /<style>([\s\S]*?)<\/style>/.exec(mock("v0.2"))![1].trim();
    expect(css).toContain(mockCss);
  });
});

describe("BrandBlock", () => {
  it("renders nothing without company info (v0.2 header unchanged)", () => {
    expect(renderToStaticMarkup(<BrandBlock branding={null} />)).toBe("");
    expect(renderToStaticMarkup(<BrandBlock branding={{ company_name: null, logo_src: null }} />)).toBe("");
  });
  it("name only / logo only / both, escaped", () => {
    const n = renderToStaticMarkup(<BrandBlock branding={{ company_name: "<b>ACME</b>", logo_src: null }} />);
    expect(n).toContain("&lt;b&gt;ACME&lt;/b&gt;");
    expect(n).not.toContain("<img");
    const l = renderToStaticMarkup(<BrandBlock branding={{ company_name: null, logo_src: "/logo.png" }} />);
    expect(l).toContain('alt="회사 로고"');
    expect(l).not.toContain("<strong>");
    expect(l).toContain("max-width:150px");
  });
});

describe("Lifecycle", () => {
  it("status options match mockup v0.3 labels", () => {
    for (const [v, label] of statusOptions) expect(mock("v0.3")).toContain(`['${v}','${label}']`);
  });
  it("JSON and CSV use identical filters", () => {
    const f = { status: "expired" as const, endFrom: "2021-11-28", endTo: "2026-11-28", products: ["k8s"], phases: ["eos"], q: " ubu " };
    const j = new URL(lifecycleQuery(f), "http://x");
    const c = new URL(lifecycleQuery(f, "csv"), "http://x");
    c.searchParams.delete("format");
    expect(c.searchParams.toString()).toBe(j.searchParams.toString());
    expect(j.searchParams.get("q")).toBe("ubu");
  });
  it("drops malformed dates", () => {
    expect(lifecycleQuery({ status: "all", endFrom: "2021-1-1" })).toBe("/api/v1/public/lifecycle?status=all");
  });
  it("only https evidence becomes a link", () => {
    expect(safeEvidenceUrl("javascript:alert(1)")).toBeNull();
    expect(safeEvidenceUrl("http://vendor.example.test")).toBeNull();
    expect(safeEvidenceUrl("https://vendor.example.test/a")).toBe("https://vendor.example.test/a");
  });
  it("table shows Unknown without inventing a date and links evidence safely", () => {
    const base: LifeRow = { product: "FIXTURE OS", product_slug: "fixture-os", branch: "1", phase: "general",
      edition: null, distribution: null, end_date: null, status: "unknown", date_kind: "unknown", provenance: "unknown",
      support_conditions: null, calculation_basis: null, source_url: null, verified_at: null };
    const html = renderToStaticMarkup(<LifecycleTable rows={[base,
      { ...base, branch: "2", end_date: "2023-03-31", status: "expired", date_kind: "actual", provenance: "official",
        source_url: "https://vendor.example.test/lc", verified_at: "2026-11-28T01:02:03+00:00" }]} />);
    expect(html).toContain("근거 미확인");
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain('target="_blank"');
    expect(html.match(/\d{4}-\d{2}-\d{2}/g)).toEqual(["2023-03-31", "2026-11-28"]);
  });
  it("public view never shows approval controls; admin view does", () => {
    const row: LifeRow = { product: "FIXTURE OS", product_slug: "fixture-os", branch: "9", phase: "general",
      edition: null, distribution: null, end_date: "2099-08-31", status: "supported", date_kind: "planned",
      provenance: "official", support_conditions: null, calculation_basis: null,
      source_url: "https://vendor.example.test/lc", verified_at: null, id: "r1", approval: "pending",
      published_end_date: "2099-05-31", published_precision: "day" };
    expect(renderToStaticMarkup(<LifecycleTable rows={[row]} />)).not.toContain("공개 상태");
    const html = renderToStaticMarkup(<LifecycleTable rows={[row, { ...row, id: "r2", approval: "approved",
      published_end_date: null, published_precision: null }]} approval={{ selected: new Set(["r1"]), toggle: () => {} }} />);
    expect(html).toContain("공개 상태");
    expect(html).toContain("승인 대기");
    expect(html).toContain("현재 공개: 2099-05-31");
    expect(html.match(/type="checkbox"/g)?.length).toBe(2);  // any row can be selected (승인 / 공개 취소)
    const off = renderToStaticMarkup(<LifecycleTable rows={[{ ...row, approval: "unpublished", public: false,
      published_end_date: null, published_precision: null }]} approval={{ selected: new Set(), toggle: () => {} }} />);
    expect(off).toContain("공개 취소됨");
  });
  it("admin scope uses the admin endpoint with the same filters; pending ids", () => {
    expect(lifecycleQuery({ status: "expired", q: "os" }, "csv", "admin")).toBe("/api/v1/admin/lifecycle?status=expired&q=os&format=csv");
    expect(lifecycleQuery({ status: "all" })).toBe("/api/v1/public/lifecycle?status=all");
    expect(pendingIds([{ id: "a", approval: "pending" }, { id: "b", approval: "approved" }, { approval: "pending" }])).toEqual(["a"]);
  });
});

describe("mail labels", () => {
  it("summarizes outbox counts", () => {
    expect(summarizeCounts({ accepted: 2, failed: 1 })).toBe("릴레이 수락 2 · 실패 1");
  });
});

describe("Heading mirrors mockup heading()", () => {
  it("renders eyebrow, h1 and subtitle like the mockup", async () => {
    const { Heading } = await import("@/components/Shell");
    const html = renderToStaticMarkup(<Heading title="EOS / Lifecycle" sub="s" />);
    expect(html).toBe('<div class="eyebrow">PLAYCE / EOS / LIFECYCLE</div><h1>EOS / Lifecycle</h1><p class="muted">s</p>');
    expect(mock("v0.3")).toContain("`<div class=\"eyebrow\">PLAYCE / ${a.toUpperCase()}</div><h1>${a}</h1><p class=\"muted\">${b}</p>`");
  });
});

describe("Lifecycle summary cards follow the mockup", () => {
  it("renders 3 metric cards with mockup labels", async () => {
    const { LifecycleSummary } = await import("@/components/LifecycleView");
    const html = renderToStaticMarkup(<LifecycleSummary s={{ tracked_products: 3, supported: 2, needs_review: 1, expired_in_window: 4 }} />);
    expect(html.startsWith('<div class="grid g3"')).toBe(true);
    for (const l of ["추적 제품", "지원 중", "확인 필요"]) {
      expect(html).toContain(l);
      expect(mock("v0.3")).toContain(`metric('${l}'`);
    }
    expect(html).toContain('<div class="metric">3</div>');
    expect(renderToStaticMarkup(<LifecycleSummary s={undefined} />)).toContain('<div class="metric">—</div>');
  });
});

describe("mail helpers", () => {
  it("formats queue age in Korean units", async () => {
    const { formatAge, consentLabel } = await import("@/lib/mail");
    expect([formatAge(5), formatAge(125), formatAge(7300), formatAge(200000)]).toEqual(["5초", "2분", "2시간", "2일"]);
    expect(consentLabel.pending).toBe("동의 대기");
  });
});

describe("formatEndDate", () => {
  it("shows only the published precision", async () => {
    const { formatEndDate } = await import("@/lib/lifecycle");
    expect(formatEndDate({ end_date: "2099-05-31", precision: "month" })).toBe("2099-05");
    expect(formatEndDate({ end_date: "2099-05-31", precision: "day" })).toBe("2099-05-31");
    expect(formatEndDate({ end_date: null, precision: "day" })).toBe("—");
  });
});

describe("attributionsFor", () => {
  it("lists license notices only for openly licensed sources present", async () => {
    const { attributionsFor } = await import("@/lib/lifecycle");
    expect(attributionsFor([{ product_slug: "rocky" }, { product_slug: "kubernetes" }, { product_slug: "rocky" }, { product_slug: "ubuntu" }]))
      .toEqual(["Kubernetes 릴리스 정보 © The Kubernetes Authors, CC BY 4.0", "Rocky Linux 릴리스 정보 © Rocky Enterprise Software Foundation, CC BY-SA 4.0"]);
  });
});

describe("최종 확인일 / 확인 페이지", () => {
  it("formats the check date in KST", async () => {
    const { formatCheckedDate, todayKst } = await import("@/lib/lifecycle");
    expect(formatCheckedDate("2049-12-29T15:00:00+00:00")).toBe("2049-12-30");
    expect(formatCheckedDate("2049-12-29T14:59:00")).toBe("2049-12-29");  // naive = UTC
    expect(formatCheckedDate(null)).toBe("—");
    expect(todayKst(new Date("2050-01-01T16:00:00Z"))).toBe("2050-01-02");
  });
  it("table shows 최종 확인일 and 확인 페이지 link, marks manual entries", () => {
    const html = renderToStaticMarkup(
      <LifecycleTable rows={[{ product: "Red Hat Enterprise Linux", product_slug: "rhel", branch: "99", phase: "security", edition: null,
        distribution: null, end_date: "2099-05-31", precision: "day", status: "supported", date_kind: "planned", provenance: "official",
        entry_method: "manual", support_conditions: null, calculation_basis: null,
        source_url: "https://access.redhat.com/product-life-cycles/", verified_at: "2049-12-29T15:00:00+00:00" }]} />);
    expect(html).toContain("최종 확인일");
    expect(html).toContain("2049-12-30");
    expect(html).toContain("직접 입력");
    expect(html).toMatch(/<a class="evidence" href="https:\/\/access\.redhat\.com\/product-life-cycles\/"[^>]*>확인 페이지<\/a>/);
  });
});

describe("Versions (Phase 2)", () => {
  it("public table has no approval controls; links release pages safely", async () => {
    const { VersionsTable } = await import("@/components/VersionsView");
    const items = [{ product: "FIXTURE", product_slug: "fixture", repo: "example/fixture", rows: [
      { version: "9.2.1", minor: "9.2", channel: "stable", kind: "latest" as const, released_at: "2099-02-10T00:00:00Z",
        source_url: "https://github.com/example/fixture/releases/tag/v9.2.1", verified_at: null, support: "supported" as const, eos_end_date: "2100-01-01" },
      { version: "9.3.0-rc.1", minor: "9.3", channel: "prerelease", kind: "prerelease" as const, released_at: null,
        source_url: "javascript:alert(1)", verified_at: null }] }];
    const html = renderToStaticMarkup(<VersionsTable items={items} />);
    expect(html).toContain("최신 안정판");
    expect(html).toContain("지원 중");
    expect(html).not.toContain("javascript:");
    expect(html).not.toContain("공개 상태");
    const adm = renderToStaticMarkup(<VersionsTable items={[{ ...items[0], rows: [{ ...items[0].rows[0], id: "a", approval: "pending" as const }] }]} admin selected={new Set()} toggle={() => {}} />);
    expect(adm).toContain("승인 대기");
  });
  it("counts recent stable releases", async () => {
    const { recentReleases } = await import("@/lib/versions");
    const now = new Date("2099-02-12T00:00:00Z");
    const rows = [{ version: "1", minor: null, channel: "stable", kind: "latest" as const, released_at: "2099-02-10T00:00:00Z", source_url: null, verified_at: null },
      { version: "2", minor: null, channel: "prerelease", kind: "prerelease" as const, released_at: "2099-02-11T00:00:00Z", source_url: null, verified_at: null },
      { version: "3", minor: null, channel: "stable", kind: "minor" as const, released_at: "2099-01-01T00:00:00Z", source_url: null, verified_at: null }];
    expect(recentReleases([{ product: "x", product_slug: "x", repo: "x", rows }], 7, now)).toBe(1);
  });
});

describe("Security (Phase 4)", () => {
  const row = { issuer: "github:example/fixture", advisory_id: "GHSA-aaaa-0001-0001", product_slug: "fixture", cves: ["CVE-2099-1001"],
    title: "FIXTURE <script>x</script>", severity: "high", cvss_score: 7.5, cvss_vector: null, kev: true, kev_added: "2099-02-12",
    priority: "P0" as const, status: null, affected: [{ package: "fixture", range: ">= 9.1.0, < 9.1.5", patched: "9.1.5" }],
    published_at: "2099-02-10T00:00:00Z", withdrawn: false, source_url: "https://github.com/example/fixture/security/advisories/GHSA-aaaa-0001-0001", verified_at: null };
  it("public table: priority, KEV, affected→patched, escaped text, no approval UI", async () => {
    const { SecurityTable } = await import("@/components/SecurityView");
    const html = renderToStaticMarkup(<SecurityTable rows={[row]} />);
    expect(html).toContain("P0 실제 악용");
    expect(html).toContain("CISA KEV 2099-02-12");
    expect(html).toContain("&gt;= 9.1.0, &lt; 9.1.5 → 9.1.5");
    expect(html).not.toContain("<script>");
    expect(html).not.toContain("공개 상태");
  });
  it("admin table flags changed advisories", async () => {
    const { SecurityTable } = await import("@/components/SecurityView");
    const html = renderToStaticMarkup(<SecurityTable rows={[{ ...row, id: "a", approval: "approved" as const, changed_since_approval: true }]} admin selected={new Set()} toggle={() => {}} />);
    expect(html).toContain("변경됨 · 재승인 필요");
  });
  it("query builder", async () => {
    const { securityQuery } = await import("@/lib/security");
    expect(securityQuery("public", { priority: "P0", q: "CVE" }, true)).toBe("/api/v1/public/security?priority=P0&q=CVE&format=csv");
    expect(securityQuery("admin", { state: "changed" })).toBe("/api/v1/admin/security?state=changed");
  });
});

describe("Kubespray compatibility (Phase 3)", () => {
  it("links each version to its file line, shows 미확인 and 미검증", async () => {
    const { CompatTable } = await import("@/components/CompatView");
    const cell = (v: string | null) => ({ version: v, source_url: v ? "https://github.com/kubernetes-sigs/kubespray/blob/aaaa/x.yml#L3" : null, file_path: "x.yml", line: 3, variable: "x", expression: v ? null : "{{ lookup() }}" });
    const m = { components: [{ key: "kubernetes", label: "Kubernetes" }, { key: "cert-manager", label: "cert-manager" }],
      upstream: { kubernetes: { version: "9.37.0", source_url: "https://github.com/kubernetes/kubernetes/releases/tag/v9.37.0" } },
      releases: [{ tag: "v2.99.1", sha: "a".repeat(40), released_at: null, source_url: "https://github.com/kubernetes-sigs/kubespray/releases/tag/v2.99.1",
        tree_url: "https://github.com/kubernetes-sigs/kubespray/tree/aaaa", validated: false, validation_note: null, gaps: [],
        kubernetes_supported: { min: "9.34.0", max: "9.36.4", source_url: null },
        components: { kubernetes: cell("9.36.4"), "cert-manager": cell(null) } }] };
    const html = renderToStaticMarkup(<CompatTable m={m} />);
    expect(html).toContain("#L3");
    expect(html).toContain("미확인");
    expect(html).toContain("미검증");
    expect(html).toContain("9.34.0 ~ 9.36.4");
    expect(html).toContain("9.37.0");
  });
});

describe("Report Studio (Phase 6)", () => {
  const m = { kind: "weekly" as const, issue_label: "ISSUE 2099-W11", title: "T", period: ["2099-03-04", "2099-03-10"] as [string, string],
    blocks: [{ key: "topic", type: "topic" as const, heading: "01", title: "<i>x</i>", summary: "s" },
      { key: "platform", type: "table" as const, heading: "02", note: "", columns: ["제품", "버전"],
        rows: [{ cells: ["Kubernetes", "9.2.1"], source_url: "https://github.com/k/k/releases/tag/v9.2.1", include: true },
               { cells: ["Hidden", "0"], source_url: "javascript:x", include: false }] },
      { key: "foot", type: "foot" as const }] };
  it("edits payload carries only wording, selection and order", async () => {
    const { editsFrom, moveBlock } = await import("@/lib/reports");
    const e = editsFrom(m) as { order: string[]; blocks: Record<string, unknown>[] };
    expect(e.order).toEqual(["topic", "platform", "foot"]);
    expect(e.blocks[1]).toEqual({ key: "platform", note: "", include: [true, false], image: null, limit: null });
    expect(JSON.stringify(e)).not.toContain("9.2.1");  // facts are never sent
    expect(moveBlock(m, "platform", -1).blocks.map((b) => b.key)).toEqual(["platform", "topic", "foot"]);
    expect(moveBlock(m, "platform", 1)).toBe(m);  // foot stays last
  });
  it("paper renders included rows only, escaped", async () => {
    const { Paper } = await import("@/components/Paper");
    const html = renderToStaticMarkup(<Paper m={m} />);
    expect(html).toContain("&lt;i&gt;x&lt;/i&gt;");
    expect(html).toContain("9.2.1");
    expect(html).not.toContain("Hidden");
    expect(html).toContain("TECH WEEKLY");
  });
});

describe("표시 개수 (table display limit)", () => {
  const rows = ["a", "b", "c", "d"].map((x, i) => ({ cells: [x, `1.${i}.0`], source_url: null, include: x !== "b" }));
  const m = { kind: "weekly" as const, issue_label: "I", title: "T",
    blocks: [{ key: "security", type: "table" as const, heading: "04", note: "", columns: ["n", "v"], rows, limit: 2 },
      { key: "foot", type: "foot" as const }] };
  it("cuts included rows at the limit and counts the rest", async () => {
    const { visibleRows, editsFrom } = await import("@/lib/reports");
    expect(visibleRows(m.blocks[0])).toEqual({ rows: [rows[0], rows[2]], hidden: 1 });
    expect(visibleRows({ ...m.blocks[0], limit: null }).hidden).toBe(0);
    expect((editsFrom(m) as { blocks: Record<string, unknown>[] }).blocks[0].limit).toBe(2);
  });
  it("paper prints only the visible rows plus '외 N건 생략'", async () => {
    const { Paper } = await import("@/components/Paper");
    const html = renderToStaticMarkup(<Paper m={m} />);
    expect(html).toContain("1.2.0");
    expect(html).not.toContain("1.3.0");
    expect(html).toContain("외 1건 생략");
    const none = renderToStaticMarkup(<Paper m={{ ...m, blocks: [{ ...m.blocks[0], limit: 0 }, m.blocks[1]] }} />);
    expect(none).toContain("3건은 지면 관계로 생략했습니다.");
  });
  it("empty weekly version tables say no version was released this week", async () => {
    const { Paper } = await import("@/components/Paper");
    const html = renderToStaticMarkup(<Paper m={{ ...m, blocks: [{ key: "platform", type: "table" as const, heading: "02", columns: ["n"], rows: [] },
      { key: "security", type: "table" as const, heading: "04", columns: ["n"], rows: [] }, m.blocks[1]] }} />);
    expect(html).toContain("금주에 발표된 버전 정보는 없습니다.");
    expect(html).toContain("해당 기간에 승인된 항목이 없습니다.");
  });
});

describe("회사 이미지 (F09)", () => {
  const sha = "a".repeat(64);
  const img = { sha256: sha, title: "구성도", credit: "자체 제작", width: 320, height: 180, size: "s" as const, caption: "<b>캡션</b>" };
  const m = { kind: "weekly" as const, issue_label: "I", title: "T",
    blocks: [{ key: "topic", type: "topic" as const, heading: "01", title: "t", summary: "s", image: img },
      { key: "foot", type: "foot" as const }] };
  it("edits send only the reference, size and caption", async () => {
    const { editsFrom } = await import("@/lib/reports");
    const e = editsFrom(m) as { blocks: Record<string, unknown>[] };
    expect(e.blocks[0].image).toEqual({ sha256: sha, size: "s", caption: "<b>캡션</b>" });
  });
  it("paper shows the picture with its credit, escaped, from the given base", async () => {
    const { Paper } = await import("@/components/Paper");
    const pub = renderToStaticMarkup(<Paper m={m} />);
    expect(pub).toContain(`src="/api/v1/public/images/${sha}"`);
    expect(pub).toContain("max-width:40%");
    expect(pub).toContain("&lt;b&gt;캡션&lt;/b&gt; · 출처: 자체 제작");
    const adm = renderToStaticMarkup(<Paper m={m} imageBase="/api/v1/admin/company-images/" />);
    expect(adm).toContain(`src="/api/v1/admin/company-images/${sha}"`);
    const bad = renderToStaticMarkup(<Paper m={{ ...m, blocks: [{ ...m.blocks[0], image: { ...img, sha256: "../x" } }, m.blocks[1]] }} />);
    expect(bad).not.toContain("<img");
  });
});

describe("news block + Red Hat attribution", () => {
  it("news rows link with their own label", async () => {
    const { Paper } = await import("@/components/Paper");
    const m = { kind: "weekly" as const, issue_label: "I", title: "T", blocks: [
      { key: "news", type: "table" as const, heading: "06 / 이번 주 기술 뉴스 (토픽 참고)", columns: ["제목", "반응"], link_label: "원문",
        rows: [{ cells: ["FIXTURE", "900점"], source_url: "https://example.test/a", include: true }] }, { key: "foot", type: "foot" as const }] };
    const html = renderToStaticMarkup(<Paper m={m} />);
    expect(html).toContain(">원문<");
    expect(html).not.toContain(">공식 출처<");
  });
});
