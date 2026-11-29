// Same-origin calls to /api (rewritten to FastAPI). Auth is the file-login session cookie
// (HttpOnly); unsafe methods echo the CSRF cookie in X-CSRF-Token. The frontend never holds
// secrets and never decides authorization.
const SAFE = new Set(["GET", "HEAD", "OPTIONS"]);

export function readCookie(name: string, cookie: string = typeof document === "undefined" ? "" : document.cookie): string | null {
  for (const part of cookie.split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return decodeURIComponent(v.join("="));
  }
  return null;
}
export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  if (!SAFE.has((init.method ?? "GET").toUpperCase())) {
    const csrf = readCookie("makenna_csrf");
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  const res = await fetch(path, { ...init, headers, credentials: "same-origin", cache: "no-store" });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      if (j.detail && Array.isArray(j.detail.problems)) detail = j.detail.problems.join(" ");
      else detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, detail);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 401) return "로그인이 필요합니다.";
    if (e.status === 429) return "로그인 실패가 많아 잠시 후 다시 시도해야 합니다.";
    if (e.status === 503) return "서버 로그인 설정이 완료되지 않았습니다.";
    if (e.status >= 500) return "서버에 연결할 수 없거나 오류가 발생했습니다. 잠시 후 다시 시도하세요.";
    if (e.status === 403 && e.message === "password change required") return "먼저 비밀번호를 변경해야 합니다.";
    if (e.status === 403) return "권한이 없습니다.";
    return e.message;
  }
  return "요청을 처리하지 못했습니다.";
}
