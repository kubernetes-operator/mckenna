// Only same-site admin paths are allowed as post-login redirect targets (no open redirect).
export function safeNext(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith("/admin") || raw.startsWith("//") || raw.includes("\\") || /[\r\n]/.test(raw)) {
    return "/admin/dashboard";
  }
  return raw;
}
