// Only same-site admin paths are allowed as post-login redirect targets (no open redirect).
export function safeNext(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith("/admin") || raw.startsWith("//") || raw.includes("\\") || /[\r\n]/.test(raw)) {
    return "/admin/dashboard";
  }
  return raw;
}

// Client-side hints only; the server's policy (makenna.auth_file.password_problems) is authoritative.
export function passwordHints(username: string, next: string, confirm: string, current: string): string[] {
  const out: string[] = [];
  if (next.length < 12) out.push("비밀번호는 12자 이상이어야 합니다.");
  if (next && current && next === current) out.push("현재 비밀번호와 다른 비밀번호를 사용해야 합니다.");
  if (username && next.toLowerCase().includes(username.toLowerCase())) out.push("아이디가 들어간 비밀번호는 사용할 수 없습니다.");
  if (confirm && next !== confirm) out.push("새 비밀번호 확인이 일치하지 않습니다.");
  return out;
}
