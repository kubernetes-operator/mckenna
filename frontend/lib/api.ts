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
  constructor(public status: number, message: string, public retryAfter?: number) {
    super(message);
  }
}

/** "14분 20초" style wait text for a login lock (seconds from the server's Retry-After). */
export function formatWait(seconds: number): string {
  const s = Math.max(0, Math.ceil(seconds));
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (m === 0) return `${r}초`;
  return r ? `${m}분 ${r}초` : `${m}분`;
}

export function lockMessage(seconds: number): string {
  return `비밀번호를 여러 번 틀려 잠시 잠겼습니다. ${formatWait(seconds)} 뒤에 다시 시도할 수 있습니다.`;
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
    const header = Number(res.headers.get("Retry-After"));
    let retryAfter = Number.isFinite(header) && header > 0 ? header : undefined;
    try {
      const j = await res.json();
      if (j.detail && Array.isArray(j.detail.problems)) detail = j.detail.problems.join(" ");
      else if (j.detail && typeof j.detail.message === "string") {
        detail = j.detail.message;
        if (typeof j.detail.retry_after === "number") retryAfter = j.detail.retry_after;
      } else detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, detail, retryAfter);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 401) return "로그인이 필요합니다.";
    if (e.status === 429 && e.message === "too many failed attempts" && e.retryAfter) return lockMessage(e.retryAfter);
    if (e.status === 429) return e.retryAfter ? `요청이 많습니다. ${formatWait(e.retryAfter)} 뒤에 다시 시도하세요.` : "요청이 많습니다. 잠시 후 다시 시도하세요.";
    if (e.status === 503) return "서버 로그인 설정이 완료되지 않았습니다.";
    if (e.status >= 500) return "서버에 연결할 수 없거나 오류가 발생했습니다. 잠시 후 다시 시도하세요.";
    if (e.status === 403 && e.message === "password change required") return "먼저 비밀번호를 변경해야 합니다.";
    if (e.status === 403) return "권한이 없습니다.";
    return e.message;
  }
  return "요청을 처리하지 못했습니다.";
}
