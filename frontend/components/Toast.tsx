"use client";
import { useCallback, useRef, useState } from "react";

/** Mockup toast(): bottom-right dark box, hides after 2.8s. */
export function useToast() {
  const [msg, setMsg] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const show = useCallback((m: string) => {
    setMsg(m);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setMsg(null), 2800);
  }, []);
  const node = <div className={`toast ${msg ? "" : "hidden"}`} role="status">{msg}</div>;
  return [node, show] as const;
}
