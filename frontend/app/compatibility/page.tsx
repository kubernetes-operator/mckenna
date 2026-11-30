import { CompatView } from "@/components/CompatView";
import { Heading, PublicShell } from "@/components/Shell";

export default function CompatibilityPage() {
  return (
    <PublicShell>
      <Heading title="Kubespray 호환성" sub="릴리스 태그별 기본 구성과 Upstream 최신 버전을 비교합니다." />
      <CompatView />
    </PublicShell>
  );
}
