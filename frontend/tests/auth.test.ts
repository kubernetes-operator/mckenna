import { describe, expect, it } from "vitest";
import { readCookie } from "@/lib/api";
import { safeNext } from "@/lib/auth";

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
