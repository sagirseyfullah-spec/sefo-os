import { cookies } from "next/headers";
import { notFound } from "next/navigation";
import Shell from "@/components/Shell";

const API_URL = process.env.API_URL ?? "http://localhost:8000";

// Her sayfa açılışında erişim çerezi API'de doğrulanır; geçersizse sayfa yokmuş gibi davranılır.
async function hasAccess(): Promise<boolean> {
  const c = (await cookies()).get("sefo_erisim");
  if (!c) return false;
  try {
    const r = await fetch(`${API_URL}/api/erisim/kontrol`, {
      headers: { cookie: `sefo_erisim=${c.value}` },
      cache: "no-store",
    });
    return r.ok;
  } catch {
    return false;
  }
}

export const dynamic = "force-dynamic";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  if (!(await hasAccess())) notFound();
  return <Shell>{children}</Shell>;
}
