// Menus and labels exactly as in the approved mockups. v0.2 order is preserved;
// v0.3 only appends "Branding" and "Mail" to the admin menu.
export const publicMenus = ["Home", "Weekly", "Security", "Versions", "Lifecycle", "Compatibility", "Archive"] as const;
export const adminMenusV02 = ["Dashboard", "Jobs", "Sources", "Versions", "Security", "Lifecycle", "Compatibility",
  "Report Studio", "Publications"] as const;
export const adminMenus = [...adminMenusV02, "Branding", "Mail"] as const;

export type PublicMenu = (typeof publicMenus)[number];
export type AdminMenu = (typeof adminMenus)[number];

export const labels: Record<string, string> = {
  Home: "홈", Weekly: "주간 뉴스레터", Security: "보안 권고", Versions: "버전 추적", Lifecycle: "EOS / Lifecycle",
  Compatibility: "호환성", Archive: "아카이브", Dashboard: "대시보드", Jobs: "작업 관리", Sources: "출처 관리",
  "Report Studio": "리포트 편집", Publications: "발행 이력", Branding: "회사 정보", Mail: "메일 발송",
};

export const slug = (menu: string) => menu.toLowerCase().replace(/\s+/g, "-");

export const publicHref = (m: string) => (m === "Home" ? "/" : `/${slug(m)}`);
export const adminHref = (m: string) => `/admin/${slug(m)}`;

export const menuFromSlug = (list: readonly string[], s: string) => list.find((m) => slug(m) === s);
