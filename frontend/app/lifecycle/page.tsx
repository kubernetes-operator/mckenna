import { LifecycleView } from "@/components/LifecycleView";
import { Heading, PublicShell } from "@/components/Shell";

export default function LifecyclePage() {
  return (
    <PublicShell>
      <Heading title="EOS / Lifecycle" sub="제품별 지원 종료 일정과 최근 5년 지원 종료 이력 · 각 행에 공식 원문 링크와 확인 시각" />
      <LifecycleView />
    </PublicShell>
  );
}
