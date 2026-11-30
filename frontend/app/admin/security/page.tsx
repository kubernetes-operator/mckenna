"use client";
import { AdminShell, Heading } from "@/components/Shell";
import { SecurityView } from "@/components/SecurityView";
import { useToast } from "@/components/Toast";

export default function AdminSecurityPage() {
  const [toastNode, toast] = useToast();
  return (
    <AdminShell>
      <Heading title="보안 권고" sub="공식 권고 수집 결과 · 신규/변경 감지 · 승인 후 공개" />
      <SecurityView admin toast={toast} />
      {toastNode}
    </AdminShell>
  );
}
