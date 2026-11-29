"use client";
// Header / public nav / admin sidebar with the mockup's markup and classes (v0.2 approved UX).
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { api, ApiError } from "@/lib/api";
import { adminHref, adminMenus, labels, publicHref, publicMenus } from "@/lib/menus";

// Mirrors mockup heading(): eyebrow `PLAYCE / TITLE`, h1, muted subtitle.
export function Heading({ title, sub }: { title: string; sub: string }) {
  return (
    <>
      <div className="eyebrow">PLAYCE / {title.toUpperCase()}</div>
      <h1>{title}</h1>
      <p className="muted">{sub}</p>
    </>
  );
}

interface Me { subject: string; role: string; must_change?: boolean }

function Header({ admin, user }: { admin: boolean; user?: Me | null }) {
  const router = useRouter();
  const path = usePathname() ?? "/";
  async function logout() {
    try { await api("/api/v1/auth/logout", { method: "POST" }); } catch { /* cookie may already be gone */ }
    router.replace("/login");
  }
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
      <div className="row">
        {admin && user ? (
          <>
            <span className="muted">{user.subject} · {user.role}</span>
            <button onClick={() => router.push("/admin/password")}>비밀번호 변경</button>
            <button onClick={logout}>로그아웃</button>
          </>
        ) : null}
        <button onClick={() => router.push(admin ? "/" : "/admin/dashboard")}>{admin ? "공개 포털 보기" : "관리자"}</button>
      </div>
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

export const PASSWORD_PATH = "/admin/password";

export function AdminShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const path = usePathname() ?? "";
  const [user, setUser] = useState<Me | null>(null);
  useEffect(() => {
    api<Me>("/api/v1/auth/me").then((me) => {
      setUser(me);
      // first login with the operator's temporary password: nothing else is reachable until changed
      if (me.must_change && path !== PASSWORD_PATH) router.replace(PASSWORD_PATH);
    }).catch((e) => {
      if (e instanceof ApiError && e.status === 401) router.replace(`/login?next=${encodeURIComponent(path)}`);
    });
  }, [path, router]);
  return (
    <>
      <Header admin user={user} />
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
