import { motion } from "framer-motion";
import {
  ArrowLeftRight,
  Bell,
  BookOpen,
  BotMessageSquare,
  ChartPie,
  ShieldAlert,
  ChevronsLeft,
  ChevronsRight,
  LayoutDashboard,
  LogOut,
  Menu,
  QrCode,
  ScanLine,
  Send,
  Settings,
  ShieldCheck,
  Users,
} from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { type ReactNode, useEffect, useState } from "react";
import { Link, Navigate, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { initials } from "@/lib/format";
import { useTheme } from "@/lib/theme";
import { api } from "@/lib/api";
import { useLiveNotifications } from "@/lib/live";
import { useUnreadCount } from "@/lib/queries";
import type { Me, Theme } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Logo, WaveMark } from "./Logo";
import { Button } from "./ui/button";
import { SheetContent } from "./ui/dialog";
import {
  DropdownContent,
  DropdownItem,
  DropdownLabel,
  DropdownMenu,
  DropdownRadioGroup,
  DropdownRadioItem,
  DropdownSeparator,
  DropdownTrigger,
} from "./ui/menu";
import { Tip } from "./ui/misc";

const NAV = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { to: "/send", label: "Send money", icon: Send },
  { to: "/receive", label: "Receive", icon: QrCode },
  { to: "/scan", label: "Scan and pay", icon: ScanLine },
  { to: "/transactions", label: "Transactions", icon: ArrowLeftRight },
  { to: "/insights", label: "Insights", icon: ChartPie },
  { to: "/assistant", label: "Assistant", icon: BotMessageSquare },
  { to: "/beneficiaries", label: "Beneficiaries", icon: Users },
  { to: "/notifications", label: "Notifications", icon: Bell },
  { to: "/settings", label: "Settings", icon: Settings },
];
const ADMIN = { to: "/admin", label: "Operations", icon: ShieldCheck };
const FRAUD = { to: "/fraud", label: "Fraud monitoring", icon: ShieldAlert };

function UnreadBadge({ count, collapsed }: { count: number; collapsed?: boolean }) {
  if (count <= 0) return null;
  const label = `${count} unread`;
  if (collapsed) return <span className="absolute top-2 right-3 size-2 rounded-full bg-flow" aria-label={label} />;
  return (
    <span className="ml-auto rounded-full bg-flow px-1.5 text-[12px] leading-5 font-semibold text-flow-ink tabular" aria-label={label}>
      {count > 99 ? "99+" : count}
    </span>
  );
}

function NavItems({ collapsed, onNavigate }: { collapsed?: boolean; onNavigate?: () => void }) {
  const { user } = useAuth();
  const items = user?.role === "admin" ? [...NAV, FRAUD, ADMIN] : user?.role === "fraud_analyst" ? [...NAV, FRAUD] : NAV;
  const unread = useUnreadCount().data ?? 0;
  return (
    <nav aria-label="Main" className="grid gap-0.5">
      {items.map(({ to, label, icon: Icon }) => (
        <Tip key={to} label={label} disabled={!collapsed}>
          <NavLink
            to={to}
            onClick={onNavigate}
            aria-label={collapsed ? label : undefined}
            className={({ isActive }) =>
              cn(
                "relative flex h-10 items-center gap-3 rounded-[10px] px-3 text-[15px] text-muted transition-colors hover:bg-surface-2 hover:text-ink",
                isActive && "bg-flow-soft font-medium text-ink hover:bg-flow-soft",
                collapsed && "justify-center px-0",
              )
            }
          >
            {({ isActive }) => (
              <>
                <Icon className={cn("size-[18px] shrink-0", isActive && "text-flow")} aria-hidden />
                {!collapsed && label}
                {to === "/notifications" && <UnreadBadge count={unread} collapsed={collapsed} />}
              </>
            )}
          </NavLink>
        </Tip>
      ))}
    </nav>
  );
}

function UserMenu({ collapsed }: { collapsed?: boolean }) {
  const { user, updateUser } = useAuth();
  const { theme, setTheme } = useTheme();
  const navigate = useNavigate();
  const signOut = useSignOut();
  if (!user) return null;
  const chooseTheme = (value: Theme) => {
    setTheme(value);
    // Saved to the profile too, or the next sign-in would bring back the old one.
    api<Me>("/api/v1/me", { method: "PATCH", body: { theme: value } }).then(updateUser, () => undefined);
  };
  return (
    <DropdownMenu>
      <DropdownTrigger
        className={cn(
          "flex w-full items-center gap-3 rounded-[10px] p-2 text-left transition-colors hover:bg-surface-2",
          collapsed && "justify-center",
        )}
        aria-label="Account menu"
      >
        <span className="grid size-9 shrink-0 place-items-center rounded-full bg-ink text-sm font-semibold text-paper">
          {initials(user.full_name)}
        </span>
        {!collapsed && (
          <span className="min-w-0">
            <span className="block truncate text-sm font-medium">{user.full_name}</span>
            <span className="block truncate text-[13px] text-muted">@{user.handle}</span>
          </span>
        )}
      </DropdownTrigger>
      <DropdownContent side="top" align="start" className="w-56">
        <DropdownLabel>Theme</DropdownLabel>
        <DropdownRadioGroup value={theme} onValueChange={(v) => chooseTheme(v as Theme)}>
          <DropdownRadioItem value="system">Match device</DropdownRadioItem>
          <DropdownRadioItem value="light">Light</DropdownRadioItem>
          <DropdownRadioItem value="dark">Dark</DropdownRadioItem>
        </DropdownRadioGroup>
        <DropdownSeparator />
        <DropdownItem onSelect={() => navigate("/settings")}>
          <Settings /> Settings
        </DropdownItem>
        <DropdownItem onSelect={() => window.open("/docs", "_blank", "noopener")}>
          <BookOpen /> API documentation
        </DropdownItem>
        <DropdownSeparator />
        <DropdownItem onSelect={signOut}>
          <LogOut /> Sign out
        </DropdownItem>
      </DropdownContent>
    </DropdownMenu>
  );
}

export function AppShell() {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("ps-sidebar") === "collapsed");
  const [menuOpen, setMenuOpen] = useState(false);
  const { pathname } = useLocation();
  const unread = useUnreadCount().data ?? 0;
  useLiveNotifications(true);

  useEffect(() => {
    localStorage.setItem("ps-sidebar", collapsed ? "collapsed" : "open");
  }, [collapsed]);

  return (
    <div className="min-h-dvh">
      <a href="#main" className="sr-only z-50 rounded bg-surface px-3 py-2 focus:not-sr-only focus:fixed focus:top-3 focus:left-3">
        Skip to content
      </a>

      {/* Desktop sidebar */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-30 hidden flex-col border-r border-line bg-surface transition-[width] duration-200 lg:flex",
          collapsed ? "w-[76px]" : "w-[248px]",
        )}
      >
        <div className={cn("flex h-16 items-center px-4", collapsed && "justify-center px-0")}>
          <Link to="/dashboard" aria-label="PayStream AI dashboard">
            <Logo compact={collapsed} />
          </Link>
        </div>
        <div className="flex-1 overflow-y-auto px-3 py-2">
          <NavItems collapsed={collapsed} />
        </div>
        <div className="grid gap-1 border-t border-line p-3">
          <UserMenu collapsed={collapsed} />
          <Button
            variant="quiet"
            size="sm"
            className={cn("justify-start", collapsed && "justify-center")}
            onClick={() => setCollapsed((c) => !c)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
          >
            {collapsed ? <ChevronsRight /> : <ChevronsLeft />}
            {!collapsed && "Collapse"}
          </Button>
        </div>
      </aside>

      {/* Mobile top bar */}
      <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-line bg-surface/90 px-4 backdrop-blur lg:hidden">
        <DialogPrimitive.Root open={menuOpen} onOpenChange={setMenuOpen}>
          <DialogPrimitive.Trigger asChild>
            <Button variant="quiet" size="icon" aria-label="Open menu">
              <Menu />
            </Button>
          </DialogPrimitive.Trigger>
          <SheetContent title="Menu">
            <div className="flex h-14 items-center px-4">
              <Logo />
            </div>
            <div className="flex-1 overflow-y-auto px-3 py-2">
              <NavItems onNavigate={() => setMenuOpen(false)} />
            </div>
            <div className="border-t border-line p-3">
              <UserMenu />
            </div>
          </SheetContent>
        </DialogPrimitive.Root>
        <Link to="/dashboard" aria-label="PayStream AI dashboard">
          <WaveMark />
        </Link>
        <div className="flex">
          <Button asChild variant="quiet" size="icon" aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}>
            <Link to="/notifications" className="relative">
              <Bell />
              {unread > 0 && <span className="absolute top-2 right-2 size-2 rounded-full bg-flow" aria-hidden />}
            </Link>
          </Button>
          <Button asChild variant="quiet" size="icon" aria-label="Scan and pay">
            <Link to="/scan">
              <ScanLine />
            </Link>
          </Button>
        </div>
      </header>

      <main
        id="main"
        className={cn("transition-[padding] duration-200", collapsed ? "lg:pl-[76px]" : "lg:pl-[248px]")}
      >
        <motion.div
          key={pathname}
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.18, ease: "easeOut" }}
          className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6 lg:px-10 lg:py-10"
        >
          <Outlet />
        </motion.div>
      </main>
    </div>
  );
}

function FullPageLoader() {
  return (
    <div className="grid min-h-dvh place-items-center" role="status" aria-label="Loading PayStream">
      <WaveMark className="size-10 animate-pulse" />
    </div>
  );
}

/**
 * Leaves for the home page first, then ends the session. The other order would let the
 * sign-in guard send you to the sign-in page, set to come back to where you were.
 */
export function useSignOut() {
  const { logout } = useAuth();
  const navigate = useNavigate();
  return async () => {
    navigate("/", { replace: true });
    try {
      await logout();
    } catch {
      // The session ends locally either way.
    }
    toast.success("Signed out");
  };
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const location = useLocation();
  if (status === "loading") return <FullPageLoader />;
  if (status === "signed-out") {
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  return <>{children}</>;
}

/** Sends signed-in visitors on from the sign-in pages. */
export function GuestOnly({ children, to = "/dashboard" }: { children: ReactNode; to?: string }) {
  const { status } = useAuth();
  if (status === "loading") return <FullPageLoader />;
  if (status === "signed-in") return <Navigate to={to} replace />;
  return <>{children}</>;
}
