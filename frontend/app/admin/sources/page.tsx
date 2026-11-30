"use client";
// 출처 관리 — mockup Sources: 출처 / 방식 / 상태 / 공식 사이트 / 연결 테스트. Only catalog sources
// can be tested (no free-form URL).
import { useEffect, useState } from "react";
import { AdminShell, Heading } from "@/components/Shell";
import { useToast } from "@/components/Toast";
import { api, errorText } from "@/lib/api";
import { formatRunTime } from "@/lib/jobs";
import { safeEvidenceUrl } from "@/lib/lifecycle";

interface Src {
  key: string; job: string; product: string; name: string; kind: string; method: string; page: string; terms: string;
  enabled: boolean; last_success: string | null; last_error: string | null; testable: boolean;
  last_snapshot: { retrieved_at: string; sha256: string; http_status: number | null } | null;
}
interface TestResult { ok: boolean; error?: string; parsed?: number; ms: number; http_status?: number }

const jobName: Record<string, string> = { eos: "EOS", versions: "버전", manual: "EOS(직접 입력)" };

export default function AdminSources() {
  const [items, setItems] = useState<Src[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [testing, setTesting] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, TestResult>>({});
  const [toastNode, toast] = useToast();
  useEffect(() => { api<{ items: Src[] }>("/api/v1/admin/sources").then((d) => setItems(d.items)).catch((e) => setError(errorText(e))); }, []);

  async function test(key: string) {
    setTesting(key);
    try {
      const r = await api<TestResult>("/api/v1/admin/sources/test", { method: "POST", body: JSON.stringify({ key }) });
      setResults((x) => ({ ...x, [key]: r }));
      toast(r.ok ? `연결 정상 · ${r.parsed}건 해석 · ${r.ms}ms` : `실패 · ${r.error}`);
    } catch (e) { toast(errorText(e)); } finally { setTesting(null); }
  }

  return (
    <AdminShell>
      <Heading title="공식 출처 관리" sub="수집 Adapter 및 마지막 수집 상태 확인" />
      <div className="card">
        {error ? <p className="muted">{error}</p> : (
          <div style={{ overflow: "auto" }}>
            <table>
              <thead><tr><th>출처</th><th>종류</th><th>방식</th><th>상태</th><th>마지막 성공</th><th>마지막 원본</th><th>공식 사이트</th><th>실행</th></tr></thead>
              <tbody>{items.map((s) => {
                const href = safeEvidenceUrl(s.page);
                const t = results[s.key];
                return (
                  <tr key={s.key}>
                    <td>{s.name}<br /><span className="muted">{s.terms}</span></td>
                    <td>{jobName[s.job] ?? s.job}</td>
                    <td>{s.method}</td>
                    <td>{s.job === "manual" ? <span className="tag">직접 입력</span>
                      : !s.enabled ? <span className="tag">꺼짐</span>
                      : s.last_error ? <span className="tag urgent" title={s.last_error}>최근 실패</span>
                      : s.last_success ? <span className="tag">정상</span> : <span className="tag">수집 전</span>}
                      {s.last_error ? <><br /><span className="muted">{s.last_error}</span></> : null}</td>
                    <td>{formatRunTime(s.last_success)}</td>
                    <td>{s.last_snapshot ? <span className="muted">HTTP {s.last_snapshot.http_status} · {s.last_snapshot.sha256.slice(0, 12)}</span> : "—"}</td>
                    <td>{href ? <a className="evidence" href={href} target="_blank" rel="noopener noreferrer">공식 사이트</a> : "—"}</td>
                    <td>{s.testable ? <button type="button" disabled={testing !== null} onClick={() => test(s.key)}>
                      {testing === s.key ? "확인 중…" : "연결 테스트"}</button> : "—"}
                      {t ? <><br /><span className="muted">{t.ok ? `정상 ${t.parsed}건 ${t.ms}ms` : "실패"}</span></> : null}</td>
                  </tr>
                );
              })}</tbody>
            </table>
          </div>
        )}
        <p className="muted">연결 테스트는 공식 출처를 한 번 읽어 구조만 확인하고 저장하지 않습니다. 출처 추가·변경은 코드 검토(이용약관 확인) 후 반영합니다.</p>
      </div>
      {toastNode}
    </AdminShell>
  );
}
