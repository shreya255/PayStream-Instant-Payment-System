import { ArrowLeftRight, Bell, ChartPie, Code2, LayoutDashboard, type LucideIcon, QrCode, ScanLine, Send, Settings, ShieldAlert, ShieldCheck, Sparkle, Store, Users } from "lucide-react";
import type { Role } from "@/lib/types";

export interface NavEntry {
  to: string;
  label: string;
  icon: LucideIcon;
}

const GROUPS: { name?: string; items: NavEntry[] }[] = [
  {
    items: [
      { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
      { to: "/assistant", label: "Assistant", icon: Sparkle },
    ],
  },
  {
    name: "Pay",
    items: [
      { to: "/send", label: "Send money", icon: Send },
      { to: "/receive", label: "Receive", icon: QrCode },
      { to: "/scan", label: "Scan and pay", icon: ScanLine },
      { to: "/beneficiaries", label: "Beneficiaries", icon: Users },
    ],
  },
  {
    name: "Track",
    items: [
      { to: "/transactions", label: "Transactions", icon: ArrowLeftRight },
      { to: "/insights", label: "Insights", icon: ChartPie },
      { to: "/notifications", label: "Notifications", icon: Bell },
    ],
  },
];
const BUSINESS = {
  name: "Business",
  items: [
    { to: "/business", label: "My business", icon: Store },
    { to: "/developers", label: "Developers", icon: Code2 },
  ],
};
const FRAUD: NavEntry = { to: "/fraud", label: "Fraud monitoring", icon: ShieldAlert };
const ADMIN: NavEntry = { to: "/admin", label: "Operations", icon: ShieldCheck };
const SETTINGS: NavEntry = { to: "/settings", label: "Settings", icon: Settings };

/** The menu for a role. Staff pages are listed only for the people who can open them. */
export function navFor(role?: Role) {
  const staff = role === "admin" ? [FRAUD, ADMIN] : role === "fraud_analyst" ? [FRAUD] : [];
  return [...GROUPS, BUSINESS, ...(staff.length ? [{ name: "Staff", items: staff }] : []), { items: [SETTINGS] }];
}
