"use client";
// Header / public nav / admin sidebar with the mockup's markup and classes (v0.2 approved UX).
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { adminHref, adminMenus, labels, publicHref, publicMenus } from "@/lib/menus";

export function Heading({ title, sub }: { title: string; sub: string }) {
  return (
    <>
      <h1>{title}</h1>
      <p className="muted">{sub}</p>
    </>
  );
}

function Header({ admin }: { admin: boolean }) {
  const router = useRouter();
  const path = usePathname() ?? "/";
  return (
    <header>
      <div className="brand">
        <span className="logoMark"></span>PLAYCE TECH INTELLIGENCE<small>INFRASTRUCTURE RESEARCH & SECURITY</small>
      </div>
      <nav>
        {admin ? (
          <span className="muted">ADMIN WORKSPACE</span>
        ) : (
          publicMenus.map((m) => {
            const href = publicHref(m);
            const active = href === "/" ? path === "/" : path.startsWith(href);
            return (
              <button key={m} className={active ? "active" : ""} onClick={() => router.push(href)}>
                {labels[m]}
              </button>
            );
          })
        )}
      </nav>
      <button onClick={() => router.push(admin ? "/" : "/admin/dashboard")}>{admin ? "공개 포털 보기" : "관리자"}</button>
    </header>
  );
}

export function PublicShell({ children }: { children: ReactNode }) {
  return (
    <>
      <Header admin={false} />
      <main>{children}</main>
    </>
  );
}

export function AdminShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const path = usePathname() ?? "";
  return (
    <>
      <Header admin />
      <div className="admin">
        <aside className="sidebar">
          <div className="eyebrow" style={{ padding: 10 }}>MANAGEMENT</div>
          {adminMenus.map((m) => (
            <button key={m} className={path === adminHref(m) ? "active" : ""} onClick={() => router.push(adminHref(m))}>
              {labels[m]}
            </button>
          ))}
        </aside>
        <main>{children}</main>
      </div>
    </>
  );
}
