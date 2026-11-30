"use client";
// File-login screen. The v0.2/v0.3 mockups have no login screen (only a demo toggle, which must
// not be real auth), so this reuses the existing card/editor classes without new styling.
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { PublicShell } from "@/components/Shell";
import { api, ApiError, errorText, lockMessage } from "@/lib/api";
import { safeNext } from "@/lib/auth";

function LoginForm() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [unlockAt, setUnlockAt] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());

  // live countdown while locked (server value is authoritative; this only displays it)
  useEffect(() => {
    if (unlockAt === null) return;
    const t = setInterval(() => {
      setNow(Date.now());
      if (Date.now() >= unlockAt) { setUnlockAt(null); setError(null); }
    }, 1000);
    return () => clearInterval(t);
  }, [unlockAt]);
  const locked = unlockAt !== null && now < unlockAt;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ must_change?: boolean }>("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ username, password }) });
      setPassword("");
      router.replace(r.must_change ? "/admin/password" : next);
    } catch (err) {
      if (err instanceof ApiError && err.status === 429 && err.retryAfter) {
        setUnlockAt(Date.now() + err.retryAfter * 1000);
        setNow(Date.now());
      }
      setError(err instanceof ApiError && err.status === 401 ? "아이디 또는 비밀번호가 올바르지 않습니다." : errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card editor" style={{ maxWidth: 420, margin: "40px auto" }}>
      <div className="eyebrow">PLAYCE / ADMIN</div>
      <h2>관리자 로그인</h2>
      <form onSubmit={submit}>
        <label htmlFor="username">아이디</label>
        <input id="username" autoComplete="username" value={username} maxLength={64} required
          onChange={(e) => setUsername(e.target.value)} />
        <label htmlFor="password">비밀번호</label>
        <input id="password" type="password" autoComplete="current-password" value={password} maxLength={1024} required
          onChange={(e) => setPassword(e.target.value)} />
        <button className="primary" type="submit" disabled={busy || locked}>{busy ? "확인 중…" : locked ? "잠김" : "로그인"}</button>
      </form>
      {locked && unlockAt ? <p className="muted" role="alert">{lockMessage((unlockAt - now) / 1000)}</p>
        : error ? <p className="muted" role="alert">{error}</p> : null}
      <p className="muted">15분 안에 비밀번호를 5번 틀리면 잠시 로그인이 잠깁니다. 계정은 서버 관리자가 사용자 파일로 관리합니다.</p>
    </div>
  );
}

export default function LoginPage() {
  return (
    <PublicShell>
      <Suspense fallback={null}>
        <LoginForm />
      </Suspense>
    </PublicShell>
  );
}
