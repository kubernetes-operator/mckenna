// React mirror of mockup v0.3 brandBlock() and backend branding.render_brand_block_html().
// No company name and no logo => renders nothing, so the v0.2 publication header is unchanged.
export interface Branding {
  company_name: string | null;
  logo_src: string | null;
}

export function BrandBlock({ branding }: { branding: Branding | null }) {
  if (!branding || (!branding.company_name && !branding.logo_src)) return null;
  return (
    <div className="row" style={{ justifyContent: "flex-start", margin: "10px 0" }}>
      {branding.logo_src ? (
        <img src={branding.logo_src} alt="회사 로고" style={{ maxWidth: 150, maxHeight: 48, objectFit: "contain" }} />
      ) : null}
      {branding.company_name ? <strong>{branding.company_name}</strong> : null}
    </div>
  );
}
