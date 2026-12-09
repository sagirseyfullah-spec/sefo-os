"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { installMediaControl, pauseAll } from "@/lib/mediaControl";
import { NAV } from "@/lib/nav";

export default function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  useEffect(() => { installMediaControl(); }, []);
  // Sayfa değişince arka planda çalmaya devam eden medya kalmasın.
  useEffect(() => () => pauseAll(), [path]);
  return (
    <div className="shell">
      <aside className={`sidebar ${open ? "open" : ""}`} onClick={() => setOpen(false)}>
        <div className="brand">SEFO OS</div>
        <nav className="nav">
          {NAV.map((n) => (
            <Link key={n.href} href={n.href} className={path === n.href ? "active" : ""}>
              <span>{n.label}</span>
              {n.phase && n.phase !== "F1" && <span className="tag">{n.phase.replace("F", "Faz ")}</span>}
            </Link>
          ))}
        </nav>
      </aside>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div className="topbar">
          <button className="btn" onClick={() => setOpen(true)} aria-label="Menü">☰</button>
          <span className="brand" style={{ padding: 0 }}>SEFO OS</span>
          <span style={{ width: 40 }} />
        </div>
        <main className="main">{children}</main>
      </div>
    </div>
  );
}
