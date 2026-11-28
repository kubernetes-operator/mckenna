import { notFound } from "next/navigation";
import { AdminShell, Heading } from "@/components/Shell";
import { adminMenus, labels, menuFromSlug } from "@/lib/menus";

// Existing v0.2 admin menus keep their place in the sidebar; their screens are Phase 4/6 scope.
export default async function AdminMenuPage({ params }: { params: Promise<{ menu: string }> }) {
  const { menu } = await params;
  const m = menuFromSlug(adminMenus, menu);
  if (!m) notFound();
  return (
    <AdminShell>
      <Heading title={labels[m]} sub="이 화면은 승인 목업(v0.2) 기준으로 이후 Phase에서 구현합니다." />
    </AdminShell>
  );
}
