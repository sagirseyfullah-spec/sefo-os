export type NavItem = { href: string; label: string; phase?: string };

// Ana menü (şartname §12). "phase": henüz yapılmamış bölümler için dürüst etiket.
export const NAV: NavItem[] = [
  { href: "/", label: "Genel Bakış" },
  { href: "/concert-studio", label: "Concert Studio", phase: "F1" },
  { href: "/faceless-studio", label: "Faceless Studio", phase: "F2" },
  { href: "/music-library", label: "Music Library" },
  { href: "/medya-arsivi", label: "Medya Arşivi" },
  { href: "/viral-radar", label: "Viral Radar", phase: "F2" },
  { href: "/onay-merkezi", label: "Onay Merkezi" },
  { href: "/yayin-merkezi", label: "Yayın Merkezi", phase: "F3" },
  { href: "/analytics", label: "Analytics", phase: "F3" },
  { href: "/ai-memory", label: "AI Memory", phase: "F4" },
  { href: "/budget", label: "Budget" },
  { href: "/ayarlar", label: "Ayarlar" },
];
