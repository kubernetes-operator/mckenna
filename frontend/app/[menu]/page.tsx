import { notFound } from "next/navigation";
import { Heading, PublicShell } from "@/components/Shell";
import { labels, menuFromSlug, publicMenus } from "@/lib/menus";

// Public menus other than Lifecycle are Phase 3/6 scope; route exists so v0.2 navigation stays intact.
export default async function PublicMenuPage({ params }: { params: Promise<{ menu: string }> }) {
  const { menu } = await params;
  const m = menuFromSlug(publicMenus, menu);
  if (!m) notFound();
  return (
    <PublicShell>
      <Heading title={labels[m]} sub="이 화면은 승인 목업(v0.2) 기준으로 이후 Phase에서 구현합니다." />
    </PublicShell>
  );
}
