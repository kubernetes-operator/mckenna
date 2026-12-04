// Logged-in admin E2E over the Chrome DevTools Protocol (no extra npm deps; Node >= 22 WebSocket).
// Driven by scripts/run_e2e.py, which provides a throwaway API/DB/account. Never use real accounts.
// Env: E2E_APP, E2E_CHROME, E2E_USER, E2E_PASS (temporary, must_change), E2E_NEWPASS, E2E_OUT
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const { E2E_APP: APP, E2E_CHROME: CHROME, E2E_USER: USER, E2E_PASS: PASS, E2E_NEWPASS: NEWPASS, E2E_OUT: OUT } = process.env;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
const check = (name, ok, detail = "") => { results.push({ name, ok: !!ok, detail }); console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? ` — ${detail}` : ""}`); };

const profile = mkdtempSync(join(tmpdir(), "mck-e2e-"));
const chrome = spawn(CHROME, ["--headless", "--no-sandbox", "--disable-gpu", "--remote-debugging-port=0",
  `--user-data-dir=${profile}`, "--window-size=1440,1000", "about:blank"], { stdio: "ignore" });

async function main() {
  const portFile = join(profile, "DevToolsActivePort");
  for (let i = 0; i < 100 && !existsSync(portFile); i++) await sleep(100);
  const port = readFileSync(portFile, "utf8").split("\n")[0];
  const { webSocketDebuggerUrl } = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
  const ws = new WebSocket(webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r, { once: true }));
  let id = 0;
  const pending = new Map();
  const listeners = [];
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); }
    else for (const l of listeners) l(m);
  });
  const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
    const mid = ++id; pending.set(mid, { res, rej }); ws.send(JSON.stringify({ id: mid, method, params, sessionId }));
  });
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId: S } = await send("Target.attachToTarget", { targetId, flatten: true });
  const cdp = (m, p) => send(m, p, S);
  await cdp("Page.enable"); await cdp("Runtime.enable");
  // auto-accept confirm() dialogs (unsubscribe confirmation), record their text
  const dialogs = [];
  listeners.push((m) => {
    if (m.method === "Page.javascriptDialogOpening" && m.sessionId === S) {
      dialogs.push(m.params.message); cdp("Page.handleJavaScriptDialog", { accept: true });
    }
  });
  const evaluate = async (expr) => (await cdp("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result.value;
  const url = () => evaluate("location.pathname + location.search");
  const text = () => evaluate("document.body.innerText");
  const waitFor = async (pred, ms = 10000) => { for (let t = 0; t < ms; t += 200) { if (await pred()) return true; await sleep(200); } return false; };
  const goto = async (path) => { await cdp("Page.navigate", { url: APP + path }); await sleep(300); };
  const shot = async (name) => { const { data } = await cdp("Page.captureScreenshot", { format: "png" }); writeFileSync(join(OUT, `${name}.png`), Buffer.from(data, "base64")); };
  // React-controlled inputs need the native setter + input event
  const fill = (sel, value) => evaluate(`(() => { const el = document.querySelector(${JSON.stringify(sel)}); if (!el) return false;
    const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set; set.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event("input", { bubbles: true })); return true; })()`);
  const click = (label) => evaluate(`(() => { const b = [...document.querySelectorAll("button")].find((x) => x.textContent.trim() === ${JSON.stringify(label)});
    if (!b) return false; b.click(); return true; })()`);

  // 1. unauthenticated admin -> login redirect with next
  await goto("/admin/branding");
  check("미로그인 관리자 접근 → 로그인 화면", await waitFor(async () => (await url()).startsWith("/login?next=%2Fadmin%2Fbranding")), await url());
  await shot("01-login");

  // 2. wrong password then correct login
  await fill("#username", USER); await fill("#password", "definitely-wrong-pw");
  await click("로그인");
  check("잘못된 비밀번호 안내", await waitFor(async () => (await text()).includes("아이디 또는 비밀번호가 올바르지 않습니다")));
  // 2a. lock: another (non-existent) account fails 5 times -> 6th shows the remaining time, button locked
  for (let i = 0; i < 6; i++) {
    await fill("#username", "e2e.lockout"); await fill("#password", `wrong-${i}-pw`);
    await click("로그인");
    await sleep(400);
  }
  check("로그인 잠금 시 남은 시간 표시", await waitFor(async () => /\d+분( \d+초)? 뒤에 다시 시도할 수 있습니다/.test(await text())));
  check("잠긴 동안 로그인 버튼 비활성", await evaluate(`[...document.querySelectorAll("button")].some(b => b.textContent.trim() === "잠김" && b.disabled)`));
  await goto("/login?next=%2Fadmin%2Fbranding");  // lock is per account: the real admin can still log in
  await waitFor(async () => !!(await evaluate("!!document.querySelector('#username')")));
  await fill("#username", USER); await fill("#password", PASS); await click("로그인");
  // first login with the temporary password: forced to the password page, other menus blocked
  check("최초 로그인 → 비밀번호 변경 화면 강제", await waitFor(async () => (await url()) === "/admin/password"), await url());
  await goto("/admin/branding");
  check("변경 전 다른 메뉴 접근 시 다시 변경 화면", await waitFor(async () => (await url()) === "/admin/password"), await url());
  await waitFor(async () => !!(await evaluate("!!document.querySelector('#newPassword')")));
  await shot("01b-password");
  await fill("#currentPassword", PASS); await fill("#newPassword", NEWPASS); await fill("#confirmPassword", NEWPASS);
  await click("변경 저장");
  check("비밀번호 변경 후 대시보드 이동", await waitFor(async () => (await url()) === "/admin/dashboard"), await url());
  await goto("/admin/branding");
  check("변경 후 관리자 메뉴 사용 가능", await waitFor(async () => (await url()) === "/admin/branding"), await url());
  check("헤더에 사용자·로그아웃 표시", await waitFor(async () => (await text()).includes(`${USER} · admin`) && (await text()).includes("로그아웃")));
  check("세션 쿠키는 스크립트로 읽을 수 없음", !(await evaluate("document.cookie")).includes("makenna_session"));

  // 3. branding: set company name -> preview
  await waitFor(async () => !!(await evaluate("!!document.querySelector('#companyInput')")));
  await fill("#companyInput", "E2E 예시 회사"); await click("적용");
  check("회사명 저장 및 미리보기", await waitFor(async () => (await evaluate("[...document.querySelectorAll('.card strong')].some(e => e.textContent === 'E2E 예시 회사')"))));
  await shot("02-branding");

  // 4. mail: add recipient, unsubscribe (confirm dialog), queue line
  await goto("/admin/mail");
  check("메일 화면 기본값: 모의 발송", await waitFor(async () => (await text()).includes("실제 메일은 전송하지 않습니다")));
  await fill("#newEmail", "e2e.user@example.test"); await click("수신자 추가");
  check("수신자 추가 · 동의 대기", await waitFor(async () => (await text()).includes("e2e.user@example.test") && (await text()).includes("동의 대기")));
  await click("수신 해지");
  check("수신 해지 확인 창 후 상태 변경", await waitFor(async () => (await text()).includes("수신 거부")), dialogs.at(-1) ?? "no dialog");
  check("대기열 현황 표시", (await text()).includes("분당 한도"));
  await shot("03-mail");

  // 5. lifecycle: cards + backfill reports partial (no official adapter), no fabricated dates
  await goto("/admin/lifecycle");
  check("EOS 통계 카드", await waitFor(async () => (await text()).includes("추적 제품") && (await text()).includes("확인 필요")));
  await click("Backfill 실행");  // no product selected -> all enabled products
  check("Backfill: 공식 출처 없음 → partial 보고(제품 미선택 포함)", await waitFor(async () => (await text()).includes("partial") && (await text()).includes("no official source adapter configured")));
  // 5b. manual official date (RHEL; fictional FIXTURE values), shows 최종 확인일 + 확인 페이지
  check("직접 입력: 확인 페이지 링크(Red Hat 공식)", await waitFor(async () => evaluate(
    "[...document.querySelectorAll('a.evidence')].some(a => a.textContent === '확인 페이지 열기' && a.href.startsWith('https://access.redhat.com/'))")));
  await fill("#mBranch", "99"); await fill("#mEnd", "2099-05-31"); await fill("#mNote", "FIXTURE Maintenance support");
  await click("공식 날짜 저장");
  check("직접 입력 저장", await waitFor(async () => (await text()).includes("새로 저장")));
  check("표에 직접 입력 · 최종 확인일 · 확인 페이지 표시", await waitFor(async () => evaluate(`(() => {
    const row = [...document.querySelectorAll("tbody tr")].find(r => r.textContent.includes("FIXTURE Maintenance support"));
    if (!row) return false;
    const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul" }).format(new Date());
    const a = row.querySelector("a.evidence");
    return row.textContent.includes("직접 입력") && row.textContent.includes(today) && a && a.textContent === "확인 페이지"
      && a.href.startsWith("https://access.redhat.com/");
  })()`)));
  // 5c. EOS approval: saved rows are pending and not public until an admin approves them
  const rowText = `(() => { const r = [...document.querySelectorAll("tbody tr")].find(r => r.textContent.includes("FIXTURE Maintenance support")); return r ? r.textContent : ""; })()`;
  check("저장 직후 승인 대기", await waitFor(async () => (await evaluate(rowText)).includes("승인 대기")));
  await goto("/lifecycle");
  await waitFor(async () => (await text()).includes("추적 제품"));
  await sleep(800);
  check("승인 전 공개 화면에 미표시", !(await text()).includes("FIXTURE Maintenance support"));
  await goto("/admin/lifecycle");
  await waitFor(async () => (await evaluate(rowText)).includes("승인 대기"));
  await evaluate(`(() => { const b = [...document.querySelectorAll("button")].find(x => x.textContent.trim().startsWith("이 목록의 대기 항목 모두 승인")); if (!b) return false; b.click(); return true; })()`);
  check("관리자 승인 → 공개 중", await waitFor(async () => (await evaluate(rowText)).includes("공개 중")));
  await shot("04-lifecycle");

  // 6. public lifecycle shows approved rows only, evidence links https only
  await goto("/lifecycle");
  check("승인 후 공개 화면에 표시", await waitFor(async () => (await text()).includes("FIXTURE Maintenance support")));
  check("공개 화면에 승인 버튼 없음", !(await text()).includes("승인 대기") && !(await text()).includes("모두 승인"));
  check("공개 EOS: 공식 원문 링크는 https만", await waitFor(async () => evaluate("(() => { const a = [...document.querySelectorAll('a.evidence')]; return a.length > 0 && a.every(x => x.href.startsWith('https://')); })()")));
  await shot("05-public-lifecycle");

  // 6b. 공개 취소: select the row, unpublish (confirm dialog), public page no longer shows it
  await goto("/admin/lifecycle");
  await waitFor(async () => (await evaluate(rowText)).includes("공개 중"));
  await evaluate(`(() => { const r = [...document.querySelectorAll("tbody tr")].find(r => r.textContent.includes("FIXTURE Maintenance support")); r.querySelector("input[type=checkbox]").click(); return true; })()`);
  await sleep(200);
  await evaluate(`(() => { const b = [...document.querySelectorAll("button")].find(x => x.textContent.trim().startsWith("선택 공개 취소")); if (!b || b.disabled) return false; b.click(); return true; })()`);
  check("공개 취소 확인 창 후 공개 취소됨", await waitFor(async () => (await evaluate(rowText)).includes("공개 취소됨")), dialogs.at(-1) ?? "no dialog");
  await goto("/lifecycle");
  await waitFor(async () => (await text()).includes("추적 제품"));
  await sleep(800);
  check("공개 취소 후 공개 화면에서 사라짐", !(await text()).includes("FIXTURE Maintenance support"));

  // 6c. 작업 관리: schedule card, "지금 수집" button, run history includes the manual run from step 5
  await goto("/admin/jobs");
  check("작업 관리: 정기 일정·지금 수집·수집 이력", await waitFor(async () => { const t = await text();
    return t.includes("정기 수집 일정") && t.includes("지금 수집") && t.includes("수동 (지금 수집)"); }));

  // 6d. 버전 추적: admin + public pages render (no live GitHub call in E2E)
  await goto("/admin/versions");
  check("관리자 버전 추적 화면", await waitFor(async () => { const t = await text(); return t.includes("버전 추적") && t.includes("이 목록의 대기 항목 모두 승인"); }));
  await goto("/versions");
  check("공개 버전 추적 화면(승인 UI 없음)", await waitFor(async () => { const t = await text(); return t.includes("추적 제품") && !t.includes("모두 승인"); }));

  // 6e. 대시보드 + 출처 관리 (connection test is not clicked: no live fetch in E2E)
  await goto("/admin/dashboard");
  check("대시보드: 승인 대기·다가오는 EOS·최근 수집", await waitFor(async () => { const t = await text();
    return t.includes("승인 대기") && t.includes("다가오는 EOS") && t.includes("최근 수집"); }));
  await goto("/admin/sources");
  check("출처 관리: 공식 출처 목록·연결 테스트 버튼", await waitFor(async () => { const t = await text();
    return t.includes("공식 출처 관리") && t.includes("연결 테스트") && t.includes("직접 입력"); }));

  // 6f. 보안 권고: admin page, watch toggle (setting only, no live fetch), public page
  await goto("/admin/security");
  check("관리자 보안 권고 화면", await waitFor(async () => { const t = await text(); return t.includes("P0 실제 악용") && t.includes("대기·변경 항목 모두 승인"); }));
  await goto("/admin/jobs");
  await waitFor(async () => (await text()).includes("보안 감시 켜기"));
  await click("보안 감시 켜기");
  check("보안 감시 켜기/끄기", await waitFor(async () => (await text()).includes("보안 감시 끄기")));
  await click("보안 감시 끄기");
  await waitFor(async () => (await text()).includes("보안 감시 켜기"));
  await goto("/security");
  check("공개 보안 권고 화면(승인 UI 없음)", await waitFor(async () => { const t = await text(); return t.includes("CISA KEV") && !t.includes("모두 승인"); }));

  // 6g. Kubespray 호환성: admin + public pages
  await goto("/admin/compatibility");
  check("관리자 Kubespray 호환성 화면", await waitFor(async () => (await text()).includes("Kubespray 호환성") && (await text()).includes("내부 검증")));
  await goto("/compatibility");
  check("공개 Kubespray 호환성 화면", await waitFor(async () => (await text()).includes("릴리스 태그별 기본 구성")));

  // 6h. Report Studio: weekly draft -> edit topic -> save -> approve -> publish -> 발행 이력 + 공개 아카이브
  await goto("/admin/report-studio");
  await waitFor(async () => (await text()).includes("주간 초안 생성"));
  await click("주간 초안 생성");
  check("주간 초안 생성: 토픽 자동 작성", await waitFor(async () => { const t = await text();
    return t.includes("콘텐츠 블록") && t.includes("자동 작성") && !t.includes("토픽 제목을 입력하세요"); }));
  check("자동 토픽 제목·100자평 채워짐", (await evaluate(`document.querySelector("#tTitle").value.length > 0 && document.querySelector("#tSummary").value.length >= 90`)) === true);
  await click("A4에 맞추기");
  check("A4에 맞추기 (실제 PDF 렌더)", await waitFor(async () => (await text()).includes("A4 한 장에 들어갑니다") || (await text()).includes("A4 한 장에 맞게"), 30000));
  await click("선택 블록 AI 재생성");
  check("AI 초안 제안(시험 모드) 검증 통과", await waitFor(async () => (await text()).includes("검증 통과")));
  await click("적용");
  check("AI 제안 적용 → 저장 안 됨 표시", await waitFor(async () => (await text()).includes("저장 안 됨")));
  await fill("#tTitle", "E2E 주간 토픽 (FIXTURE)");
  await fill("#tSummary", "가".repeat(100));
  await click("초안 저장");
  check("초안 저장 → 수정본 2", await waitFor(async () => (await text()).includes("수정본 2")));
  // 회사 이미지: upload a PNG made in the page, attach to the topic block, save, A4 check
  await evaluate(`(async () => { const c = document.createElement("canvas"); c.width = 480; c.height = 200;
    const g = c.getContext("2d"); g.fillStyle = "#2b5d8a"; g.fillRect(0, 0, 480, 200);
    const blob = await new Promise((r) => c.toBlob(r, "image/png"));
    const input = document.querySelector('input[type=file]'); const dt = new DataTransfer();
    dt.items.add(new File([blob], "e2e.png", { type: "image/png" })); input.files = dt.files;
    input.dispatchEvent(new Event("change", { bubbles: true })); return true; })()`);
  await fill('input[aria-label="이미지 이름"]', "E2E 구성도");
  await fill('input[aria-label="출처·권리 표기"]', "자체 제작 (FIXTURE)");
  await click("올리고 이 블록에 넣기");
  check("회사 이미지 업로드 → 블록에 표시", await waitFor(async () => (await evaluate(`(() => { const i = document.querySelector('.paper img[alt="E2E 구성도"]'); return !!i && i.complete && i.naturalWidth === 480; })()`)) && (await text()).includes("출처: 자체 제작 (FIXTURE)")));
  await click("크게");
  await click("초안 저장");
  check("이미지 포함 초안 저장 → 수정본 3", await waitFor(async () => (await text()).includes("수정본 3")));
  await click("A4 확인");
  check("A4 확인: 이미지 포함 1쪽 (실제 PDF 렌더)", await waitFor(async () => (await text()).includes("A4 확인 (1쪽)"), 30000));
  await shot("06-studio-company-image");
  await click("승인");
  check("승인", await waitFor(async () => (await text()).includes("승인됨")));
  await click("발행");
  check("발행(확인 창)", await waitFor(async () => (await text()).includes("발행됨")), dialogs.at(-1) ?? "no dialog");
  await goto("/admin/publications");
  check("발행 이력에 공개 중", await waitFor(async () => (await text()).includes("E2E") || (await text()).includes("공개 중")));

  // 6i. 공개 포털: 홈(실제 수치) · 주간(방금 발행한 호) · 아카이브
  await goto("/");
  check("공개 홈: hero·지표·Security Watch", await waitFor(async () => { const t = await text();
    return t.includes("운영의 방향을 찾다") && t.includes("긴급 보안 권고") && t.includes("Security Watch"); }));
  await goto("/weekly");
  check("공개 주간 뉴스레터: 발행한 호 표시", await waitFor(async () => (await text()).includes("E2E 주간 토픽")));
  check("공개 주간: 회사 이미지 공개 경로로 표시", await waitFor(async () => evaluate(`(() => { const i = document.querySelector('.paper img[alt="E2E 구성도"]'); return !!i && i.src.includes("/api/v1/public/images/") && i.complete && i.naturalWidth === 480; })()`)));
  await goto("/archive");
  check("공개 아카이브 목록", await waitFor(async () => (await text()).includes("정기 및 긴급 보고서") && (await text()).includes("주간")));

  // 7. logout
  await goto("/admin/dashboard");
  await waitFor(async () => (await text()).includes("로그아웃"));
  await click("로그아웃");
  check("로그아웃 후 로그인 화면", await waitFor(async () => (await url()).startsWith("/login")));
  await goto("/admin/mail");
  check("로그아웃 후 관리자 재접근 차단", await waitFor(async () => (await url()).startsWith("/login")));
  ws.close();
}

let failed = false;
try { await main(); } catch (e) { check("e2e script error", false, String(e)); }
finally {
  chrome.kill("SIGKILL");
  await sleep(300);
  rmSync(profile, { recursive: true, force: true });
  writeFileSync(join(OUT, "results.json"), JSON.stringify(results, null, 2));
  failed = results.some((r) => !r.ok);
  console.log(`${results.filter((r) => r.ok).length}/${results.length} passed`);
  process.exit(failed ? 1 : 0);
}
