import { describe, expect, it } from "vitest";
import { readCookie } from "@/lib/api";
import { passwordHints, safeNext } from "@/lib/auth";

describe("safeNext", () => {
  it("allows admin paths", () => expect(safeNext("/admin/mail")).toBe("/admin/mail"));
  it.each([null, "", "https://evil.example", "//evil.example/admin", "/\\evil", "/lifecycle", "/admin\r\nx"])(
    "falls back for %s", (v) => expect(safeNext(v as string | null)).toBe("/admin/dashboard"));
});

describe("readCookie", () => {
  it("reads one cookie among many", () =>
    expect(readCookie("makenna_csrf", "a=1; makenna_csrf=abc%3D; b=2")).toBe("abc="));
  it("returns null when missing", () => expect(readCookie("makenna_csrf", "a=1")).toBeNull());
});

describe("passwordHints", () => {
  it("accepts a good password", () => expect(passwordHints("admin", "Correct-Horse-9x", "Correct-Horse-9x", "password")).toEqual([]));
  it("flags short, same-as-current, username, mismatch", () => {
    expect(passwordHints("admin", "short", "", "")).toContain("비밀번호는 8자 이상이어야 합니다.");
    expect(passwordHints("admin", "same-same-same", "", "same-same-same")).toContain("현재 비밀번호와 다른 비밀번호를 사용해야 합니다.");
    expect(passwordHints("admin", "my-admin-pass-1", "", "")).toContain("아이디가 들어간 비밀번호는 사용할 수 없습니다.");
    expect(passwordHints("admin", "Correct-Horse-9x", "Correct-Horse-9y", "")).toContain("새 비밀번호 확인이 일치하지 않습니다.");
  });
});

describe("login lock message", () => {
  it("formats the remaining wait", async () => {
    const { formatWait, lockMessage, errorText, ApiError } = await import("@/lib/api");
    expect(formatWait(0)).toBe("0초");
    expect(formatWait(59.2)).toBe("1분");
    expect(formatWait(61)).toBe("1분 1초");
    expect(formatWait(900)).toBe("15분");
    expect(lockMessage(125)).toContain("2분 5초 뒤에 다시 시도");
    expect(errorText(new ApiError(429, "too many failed attempts", 30))).toContain("30초 뒤");
    expect(errorText(new ApiError(429, "too many requests", 5))).toContain("5초 뒤");
  });
});

describe("jobs labels", () => {
  it("formats run time in KST and labels triggers", async () => {
    const { formatRunTime, triggerLabel } = await import("@/lib/jobs");
    expect(formatRunTime("2026-11-30T21:00:00+00:00")).toContain("12. 01.");
    expect(formatRunTime("2026-11-30T21:00:00")).toContain("06:00");
    expect(formatRunTime(null)).toBe("—");
    expect(triggerLabel.scheduled).toBe("정기");
  });
});
