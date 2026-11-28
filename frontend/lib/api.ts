// Same-origin calls to /api (rewritten to FastAPI). Auth is the Phase 1 OIDC session;
// the frontend never holds secrets and never decides authorization.
export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(path, { ...init, headers, credentials: "same-origin", cache: "no-store" });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, detail);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 401) return "로그인이 필요합니다. (OIDC 연동 후 사용 가능)";
    if (e.status === 403) return "권한이 없습니다.";
    return e.message;
  }
  return "요청을 처리하지 못했습니다.";
}
