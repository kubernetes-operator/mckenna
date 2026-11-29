"use client";
// Password change (file login). Forced on first login when the account is flagged must_change.
// Reuses the existing card/editor classes (no new styling; the mockups have no account screen).
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { AdminShell, Heading } from "@/components/Shell";
import { api, errorText } from "@/lib/api";
import { passwordHints } from "@/lib/auth";

interface Me { subject: string; must_change?: boolean }

export default function PasswordPage() {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api<Me>("/api/v1/auth/me").then(setMe).catch(() => undefined); }, []);
  const hints = next || confirm ? passwordHints(me?.subject ?? "", next, confirm, current) : [];

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (hints.length || next !== confirm) return;
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/auth/password", { method: "POST", body: JSON.stringify({ current_password: current, new_password: next }) });
      setCurrent(""); setNext(""); setConfirm("");
      router.replace("/admin/dashboard");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminShell>
      <Heading title="비밀번호 변경" sub="파일 로그인 계정의 비밀번호를 변경합니다. 변경하면 다른 곳의 기존 로그인은 모두 종료됩니다." />
      {me?.must_change ? (
        <p className="muted" role="alert">처음 로그인하셨습니다. 임시 비밀번호를 새 비밀번호로 바꿔야 다른 메뉴를 사용할 수 있습니다.</p>
      ) : null}
      <div className="card editor" style={{ maxWidth: 480 }}>
        <form onSubmit={submit}>
          <label htmlFor="currentPassword">현재 비밀번호</label>
          <input id="currentPassword" type="password" autoComplete="current-password" value={current} maxLength={1024} required
            onChange={(e) => setCurrent(e.target.value)} />
          <label htmlFor="newPassword">새 비밀번호 (12자 이상)</label>
          <input id="newPassword" type="password" autoComplete="new-password" value={next} maxLength={1024} required
            onChange={(e) => setNext(e.target.value)} />
          <label htmlFor="confirmPassword">새 비밀번호 확인</label>
          <input id="confirmPassword" type="password" autoComplete="new-password" value={confirm} maxLength={1024} required
            onChange={(e) => setConfirm(e.target.value)} />
          <button className="primary" type="submit" disabled={busy || hints.length > 0 || !next || next !== confirm}>
            {busy ? "변경 중…" : "변경 저장"}
          </button>
        </form>
        {hints.map((h) => <p key={h} className="muted">{h}</p>)}
        {error ? <p className="muted" role="alert">{error}</p> : null}
      </div>
    </AdminShell>
  );
}
