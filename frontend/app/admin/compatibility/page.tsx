"use client";
import { CompatView } from "@/components/CompatView";
import { AdminShell, Heading } from "@/components/Shell";
import { useToast } from "@/components/Toast";

export default function AdminCompatibilityPage() {
  const [toastNode, toast] = useToast();
  return (
    <AdminShell>
      <Heading title="Kubespray 호환성" sub="태그별 기본값 수집 결과 · 승인 후 공개 · 내부 검증 표시" />
      <CompatView admin toast={toast} />
      {toastNode}
    </AdminShell>
  );
}
