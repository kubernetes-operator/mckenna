import { Heading, PublicShell } from "@/components/Shell";
import { VersionsView } from "@/components/VersionsView";

export default function VersionsPage() {
  return (
    <PublicShell>
      <Heading title="버전 추적" sub="공식 릴리스 및 지원 정책 기반 기술 자산 관리" />
      <VersionsView />
    </PublicShell>
  );
}
