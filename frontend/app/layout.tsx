import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import "./overrides.css";

export const metadata: Metadata = { title: "Playce Tech Intelligence" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <body>{children}</body>
    </html>
  );
}
