import { Heading, PublicShell } from "@/components/Shell";
import { SecurityView } from "@/components/SecurityView";

export default function SecurityPage() {
  return (
    <PublicShell>
      <Heading title="보안 권고" sub="공식 보안 권고 및 실제 악용(CISA KEV) 여부 · 각 행에 공식 원문 링크" />
      <SecurityView />
    </PublicShell>
  );
}
