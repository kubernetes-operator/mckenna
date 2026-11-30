"use client";
import { AdminShell, Heading } from "@/components/Shell";
import { useToast } from "@/components/Toast";
import { VersionsView } from "@/components/VersionsView";

export default function AdminVersionsPage() {
  const [toastNode, toast] = useToast();
  return (
    <AdminShell>
      <Heading title="버전 추적" sub="공식 GitHub 릴리스 수집 결과 · 승인 후 공개" />
      <VersionsView admin toast={toast} />
      {toastNode}
    </AdminShell>
  );
}
