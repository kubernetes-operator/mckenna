"use client";
// v0.3 mockup mailPage(): 전송 설정 + 발행/발송 정책 + 발송 이력, extended per docs/05 with
// 수신 그룹 관리 and 발송 상세/재처리. Real delivery is OFF by default and gated server-side.
import { useCallback, useEffect, useState } from "react";
import { AdminShell, Heading } from "@/components/Shell";
import { useToast } from "@/components/Toast";
import { api, errorText } from "@/lib/api";
import { campaignStatusLabel, consentLabel, formatAge, outboxStatusLabel, summarizeCounts } from "@/lib/mail";

interface MailSettings {
  enabled: boolean; auto_send: boolean; transport: "mock" | "smtp_relay" | "sendmail"; host: string | null;
  port: number; tls_mode: "starttls" | "implicit"; sender_name: string | null; sender_address: string | null;
  reply_to: string | null; secret_ref: string | null; sendmail_path: string; attach_pdf: boolean;
  env_mail_enabled: boolean; real_delivery_possible: boolean; sendmail_allowed_paths: string[];
}
interface SendmailCheck { path: string; allowed: boolean; exists: boolean; resolved: string | null; ready: boolean; problems: string[] }
interface Group { slug: string; name: string; kind: string; members: number; subscribed: number }
interface Campaign {
  id: string; publication_id: string; group_id: string; mode: string; transport: string; status: string;
  requested_by: string; approved_by: string | null; expected_count: number; by_status: Record<string, number>;
  created_at: string;
}
interface RecipientRow { id: string; email: string; display_name: string | null; consent: string; suppressed: boolean }
interface QueueMetrics {
  by_status: Record<string, number>; due_now: number; oldest_queued_seconds: number | null;
  rate_per_minute: number; rate_budget_now: number; needs_attention: number;
}
interface OutboxRow { id: string; email: string; status: string; attempts: number; last_error: string | null }

export default function MailPage() {
  const [s, setS] = useState<MailSettings | null>(null);
  const [groups, setGroups] = useState<Group[]>([]);
  const [camps, setCamps] = useState<Campaign[]>([]);
  const [detail, setDetail] = useState<{ id: string; outbox: OutboxRow[] } | null>(null);
  const [testTo, setTestTo] = useState("");
  const [smCheck, setSmCheck] = useState<SendmailCheck | null>(null);
  const [queue, setQueue] = useState<QueueMetrics | null>(null);
  const [rcptGroup, setRcptGroup] = useState("");
  const [rcpts, setRcpts] = useState<RecipientRow[]>([]);
  const [newEmail, setNewEmail] = useState("");
  const [newName, setNewName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [toastNode, toast] = useToast();

  const load = useCallback(async () => {
    try {
      setS(await api<MailSettings>("/api/v1/admin/mail/settings"));
      setGroups(await api<Group[]>("/api/v1/admin/mail/groups"));
      setCamps(await api<Campaign[]>("/api/v1/admin/mail/campaigns"));
      setQueue(await api<QueueMetrics>("/api/v1/admin/mail/queue"));
      setError(null);
    } catch (e) { setError(errorText(e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function saveSettings(patch: Partial<MailSettings>) {
    try {
      setS(await api<MailSettings>("/api/v1/admin/mail/settings", { method: "PATCH", body: JSON.stringify(patch) }));
      toast("설정 저장됨");
    } catch (e) { toast(errorText(e)); }
  }

  const loadRecipients = useCallback(async (group: string) => {
    try {
      const q = group ? `?group=${encodeURIComponent(group)}` : "";
      setRcpts(await api<RecipientRow[]>(`/api/v1/admin/mail/recipients${q}`));
    } catch (e) { toast(errorText(e)); }
  }, [toast]);
  useEffect(() => { void loadRecipients(rcptGroup); }, [rcptGroup, loadRecipients]);

  async function addRecipient(el: HTMLInputElement) {
    if (!newEmail || !el.checkValidity()) { toast("올바른 메일 주소를 입력하세요"); return; }
    try {
      const r = await api<{ created: boolean }>("/api/v1/admin/mail/recipients", {
        method: "POST",
        body: JSON.stringify({ email: newEmail, display_name: newName || null, consent: "pending", groups: rcptGroup ? [rcptGroup] : [] }),
      });
      toast(r.created ? "수신자 추가 · 동의 대기 상태" : "이미 등록된 주소 · 그룹만 반영");
      setNewEmail(""); setNewName("");
      await loadRecipients(rcptGroup); await load();
    } catch (e) { toast(errorText(e)); }
  }

  async function unsubscribe(r: RecipientRow) {
    if (!window.confirm(`${r.email} 수신을 해지합니다. 대기 중인 발송도 중단됩니다. 계속할까요?`)) return;
    try {
      await api(`/api/v1/admin/mail/recipients/${r.id}/unsubscribe`, { method: "POST" });
      toast("수신 해지 · 이후 발송 대상에서 제외");
      await loadRecipients(rcptGroup); await load();
    } catch (e) { toast(errorText(e)); }
  }

  async function removeFromGroup(r: RecipientRow) {
    try {
      await api(`/api/v1/admin/mail/groups/${encodeURIComponent(rcptGroup)}/members/${r.id}`, { method: "DELETE" });
      toast("그룹에서 제외");
      await loadRecipients(rcptGroup); await load();
    } catch (e) { toast(errorText(e)); }
  }

  async function checkSendmail() {
    try { setSmCheck(await api<SendmailCheck>("/api/v1/admin/mail/sendmail/check")); }
    catch (e) { toast(errorText(e)); }
  }

  async function sendTest(el: HTMLInputElement) {
    if (!testTo || !el.checkValidity()) { toast("올바른 수신 주소를 입력하세요"); return; }
    try {
      const r = await api<{ transport: string; real: boolean; outcome: string }>("/api/v1/admin/mail/test",
        { method: "POST", body: JSON.stringify({ to: testTo }) });
      toast(r.real ? `테스트 발송 결과: ${r.outcome}` : "모의 발송 · 실제 전송 없음");
    } catch (e) { toast(errorText(e)); }
  }

  async function importCsv(group: string, el: HTMLInputElement) {
    const f = el.files?.[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    try {
      const r = await api<{ added: number; existing: number; duplicates_in_file: number; invalid: unknown[] }>(
        `/api/v1/admin/mail/recipients/import?group=${encodeURIComponent(group)}`, { method: "POST", body: fd });
      toast(`추가 ${r.added} · 기존 ${r.existing} · 중복 ${r.duplicates_in_file} · 오류 ${r.invalid.length} (동의 대기 상태로 등록)`);
      await load();
    } catch (e) { toast(errorText(e)); }
    el.value = "";
  }

  async function openDetail(id: string) {
    try { setDetail(await api<{ id: string; outbox: OutboxRow[] }>(`/api/v1/admin/mail/campaigns/${id}`)); }
    catch (e) { toast(errorText(e)); }
  }

  async function approve(c: Campaign) {
    const ok = window.confirm(`발송 대상 ${c.expected_count}명에게 발송합니다. 대상 그룹과 건수를 확인했습니까?`);
    if (!ok) return;
    try {
      await api(`/api/v1/admin/mail/campaigns/${c.id}/approve`, { method: "POST", body: JSON.stringify({ confirmed_count: c.expected_count }) });
      toast("승인됨 · 발송 대기열에 등록");
      await load();
    } catch (e) { toast(errorText(e)); }
  }

  async function retry(row: OutboxRow) {
    let confirmUnknown = false;
    if (row.status === "unknown") {
      confirmUnknown = window.confirm("이전 전송 결과가 불명확합니다. 수신자가 메일을 받지 않았음을 확인했습니까? (중복 수신 위험)");
      if (!confirmUnknown) return;
    }
    try {
      await api(`/api/v1/admin/mail/outbox/${row.id}/retry`, { method: "POST", body: JSON.stringify({ confirm_unknown: confirmUnknown }) });
      toast("재처리 대기열에 등록");
      if (detail) await openDetail(detail.id);
    } catch (e) { toast(errorText(e)); }
  }

  return (
    <AdminShell>
      <Heading title="메일 발송" sub="Sendmail / SMTP 연동 설정 및 발송 이력" />
      {error ? <p className="muted">{error}</p> : null}
      {s ? (
        <div className="grid split">
          <div className="card editor">
            <h2>전송 설정</h2>
            <label htmlFor="transport">전송 방식</label>
            <select id="transport" value={s.transport} onChange={(e) => saveSettings({ transport: e.target.value as MailSettings["transport"] })}>
              <option value="mock">모의 발송 (기본 · 실제 전송 없음)</option>
              <option value="smtp_relay">SMTP Relay (권장)</option>
              <option value="sendmail">Local Sendmail</option>
            </select>
            {s.transport === "sendmail" ? (
              <>
                <label htmlFor="sendmailPath">Sendmail 경로 (운영자 허용 목록)</label>
                <select id="sendmailPath" value={s.sendmail_path} onChange={(e) => saveSettings({ sendmail_path: e.target.value })}>
                  {s.sendmail_allowed_paths.map((p) => <option key={p} value={p}>{p}</option>)}
                </select>
                <button onClick={checkSendmail}>Sendmail 연동 점검 (실행·발송 없음)</button>
                {smCheck ? (
                  <p className="muted">
                    <span className={`tag ${smCheck.ready ? "" : "urgent"}`}>{smCheck.ready ? "연동 가능" : "준비 안 됨"}</span>{" "}
                    {smCheck.ready ? (smCheck.resolved ?? smCheck.path) : smCheck.problems.join(" · ")}
                  </p>
                ) : null}
              </>
            ) : null}
            <label htmlFor="host">SMTP 서버</label>
            <input id="host" defaultValue={s.host ?? ""} placeholder="smtp.example.org" onBlur={(e) => saveSettings({ host: e.target.value })} />
            <label htmlFor="port">포트</label>
            <input id="port" type="number" defaultValue={s.port} onBlur={(e) => saveSettings({ port: Number(e.target.value) })} />
            <label htmlFor="tls">TLS</label>
            <select id="tls" value={s.tls_mode} onChange={(e) => saveSettings({ tls_mode: e.target.value as MailSettings["tls_mode"] })}>
              <option value="starttls">STARTTLS 필수</option>
              <option value="implicit">Implicit TLS</option>
            </select>
            <label htmlFor="sender">발신 주소</label>
            <input id="sender" type="email" defaultValue={s.sender_address ?? ""} placeholder="newsletter@example.org" onBlur={(e) => e.target.value && saveSettings({ sender_address: e.target.value })} />
            <label htmlFor="secretRef">인증 Secret 참조 (값이 아닌 이름)</label>
            <input id="secretRef" defaultValue={s.secret_ref ?? ""} placeholder="makenna-smtp" onBlur={(e) => saveSettings({ secret_ref: e.target.value })} />
            <label htmlFor="recipient">테스트 수신 주소</label>
            <input id="recipient" type="email" value={testTo} placeholder="test@example.org" onChange={(e) => setTestTo(e.target.value)} />
            <button onClick={() => sendTest(document.getElementById("recipient") as HTMLInputElement)}>
              {s.transport === "mock" ? "테스트 발송 (모의)" : "테스트 발송 (운영 승인 필요)"}
            </button>
            <p className="muted">인증 정보는 운영 Secret으로 관리합니다. {s.real_delivery_possible ? "실제 전송이 활성화되어 있습니다." : "실제 메일은 전송하지 않습니다."}</p>
          </div>
          <div className="card">
            <h2>발행 및 발송 정책</h2>
            <p>승인된 발행본만 발송 · 수신 그룹 선택 · HTML / A4 PDF · 중복 발송 방지</p>
            <label><input type="checkbox" style={{ width: "auto" }} checked={s.auto_send} disabled readOnly /> 승인 후 자동 발송 (기본 OFF)</label>
            <h2 style={{ marginTop: 24 }}>수신 그룹</h2>
            <div style={{ overflow: "auto" }}>
              <table>
                <thead><tr><th>그룹</th><th>구분</th><th>구독</th><th>CSV 등록</th></tr></thead>
                <tbody>
                  {groups.map((g) => (
                    <tr key={g.slug}>
                      <td>{g.name}</td><td>{g.kind}</td><td>{g.subscribed} / {g.members}</td>
                      <td><input type="file" accept=".csv,text/csv" aria-label={`${g.name} CSV`} onChange={(e) => importCsv(g.slug, e.currentTarget)} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <h2 style={{ marginTop: 24 }}>발송 이력</h2>
            {queue ? (
              <p className="muted">
                대기열 {queue.due_now}건{queue.oldest_queued_seconds !== null ? ` · 가장 오래된 대기 ${formatAge(queue.oldest_queued_seconds)}` : ""}
                {" · "}분당 한도 {queue.rate_per_minute} (남음 {queue.rate_budget_now})
                {queue.needs_attention ? <> · <span className="tag urgent">확인 필요 {queue.needs_attention}</span></> : null}
              </p>
            ) : null}
            <div style={{ overflow: "auto" }}>
              <table>
                <thead><tr><th>대상</th><th>상태</th><th></th></tr></thead>
                <tbody>
                  {camps.map((c) => (
                    <tr key={c.id}>
                      <td>{c.mode === "test" ? "테스트" : "운영"} · {c.expected_count}명<br /><span className="muted">요청 {c.requested_by}{c.approved_by ? ` · 승인 ${c.approved_by}` : ""} · {c.created_at.slice(0, 16).replace("T", " ")}</span></td>
                      <td><span className="tag">{campaignStatusLabel[c.status] ?? c.status}</span><br /><span className="muted">{summarizeCounts(c.by_status)}</span></td>
                      <td>
                        <button onClick={() => openDetail(c.id)}>상세</button>
                        {c.status === "pending_approval" ? <button onClick={() => approve(c)}>승인</button> : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : null}
      <div className="card section">
        <div className="row"><h2>수신자</h2>
          <select aria-label="수신 그룹 선택" style={{ maxWidth: 240 }} value={rcptGroup} onChange={(e) => setRcptGroup(e.target.value)}>
            <option value="">전체 수신자</option>
            {groups.map((g) => <option key={g.slug} value={g.slug}>{g.name}</option>)}
          </select>
        </div>
        <div className="filters">
          <input id="newEmail" type="email" placeholder="메일 주소" value={newEmail} maxLength={254} onChange={(e) => setNewEmail(e.target.value)} />
          <input placeholder="이름 (선택)" value={newName} maxLength={120} onChange={(e) => setNewName(e.target.value)} />
          <button onClick={() => addRecipient(document.getElementById("newEmail") as HTMLInputElement)}>
            {rcptGroup ? "그룹에 추가" : "수신자 추가"}
          </button>
        </div>
        <p className="muted">새 수신자는 동의 대기 상태로 등록되며, 구독 동의가 확인된 경우에만 발송 대상이 됩니다.</p>
        <div style={{ overflow: "auto" }}>
          <table>
            <thead><tr><th>메일 주소</th><th>이름</th><th>동의</th><th></th></tr></thead>
            <tbody>
              {rcpts.map((r) => (
                <tr key={r.id}>
                  <td>{r.email}</td><td>{r.display_name ?? ""}</td>
                  <td><span className={`tag ${r.suppressed ? "urgent" : ""}`}>{r.suppressed ? "수신 거부" : consentLabel[r.consent] ?? r.consent}</span></td>
                  <td>
                    {rcptGroup ? <button onClick={() => removeFromGroup(r)}>그룹 제외</button> : null}
                    {!r.suppressed ? <button onClick={() => unsubscribe(r)}>수신 해지</button> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {rcpts.length === 0 ? <p className="muted">등록된 수신자가 없습니다.</p> : null}
        </div>
      </div>
      {detail ? (
        <div className="card section">
          <div className="row"><h2>발송 상세</h2><button onClick={() => setDetail(null)}>닫기</button></div>
          <div style={{ overflow: "auto" }}>
            <table>
              <thead><tr><th>수신자</th><th>상태</th><th>시도</th><th>오류</th><th></th></tr></thead>
              <tbody>
                {detail.outbox.map((o) => (
                  <tr key={o.id}>
                    <td>{o.email}</td>
                    <td><span className={`tag ${o.status === "failed" || o.status === "unknown" ? "urgent" : ""}`}>{outboxStatusLabel[o.status] ?? o.status}</span></td>
                    <td>{o.attempts}</td>
                    <td className="muted">{o.last_error ?? ""}</td>
                    <td>{o.status === "failed" || o.status === "unknown" ? <button onClick={() => retry(o)}>재처리</button> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted">SMTP 수락(accepted)은 수신 완료를 의미하지 않습니다. 결과 불명 항목은 자동 재전송하지 않습니다.</p>
        </div>
      ) : null}
      {toastNode}
    </AdminShell>
  );
}
