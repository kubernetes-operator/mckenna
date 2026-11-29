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
    expect(passwordHints("admin", "short", "", "")).toContain("비밀번호는 12자 이상이어야 합니다.");
    expect(passwordHints("admin", "same-same-same", "", "same-same-same")).toContain("현재 비밀번호와 다른 비밀번호를 사용해야 합니다.");
    expect(passwordHints("admin", "my-admin-pass-1", "", "")).toContain("아이디가 들어간 비밀번호는 사용할 수 없습니다.");
    expect(passwordHints("admin", "Correct-Horse-9x", "Correct-Horse-9y", "")).toContain("새 비밀번호 확인이 일치하지 않습니다.");
  });
});
