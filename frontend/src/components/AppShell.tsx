import { AnimatePresence, LayoutGroup, motion } from "framer-motion";
import { Bell, BookOpen, ChevronDown, LogOut, Menu, PanelLeftClose, PanelLeftOpen, Search, Settings } from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { type ReactNode, lazy, Suspense, useEffect, useState } from "react";
import { Link, Navigate, NavLink, useLocation, useNavigate, useOutlet } from "react-router";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { initials } from "@/lib/format";
import { useLiveNotifications } from "@/lib/live";
import { useUnreadCount } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { Ambient } from "./fx/Ambient";
import { Logo, WaveMark } from "./Logo";
import { type NavEntry, navFor } from "./nav";
import { Button } from "./ui/button";
import { SheetContent } from "./ui/dialog";
import { DropdownContent, DropdownItem, DropdownMenu, DropdownSeparator, DropdownTrigger } from "./ui/menu";
import { Tip } from "./ui/misc";

const CommandPalette = lazy(() => import("./CommandPalette"));
const MOD = /Mac|iPhone|iPad/.test(navigator.userAgent) ? "⌘" : "Ctrl";

function UnreadBadge({ count, collapsed }: { count: number; collapsed?: boolean }) {
  if (count <= 0) return null;
  const label = `${count} unread`;
  if (collapsed) return <span className="absolute top-2 right-3 size-2 rounded-full bg-flow" aria-label={label} />;
  return (
    <motion.span
      key={count} // a new count springs in
      initial={{ scale: 0.4 }}
      animate={{ scale: 1 }}
      transition={{ type: "spring", stiffness: 500, damping: 18 }}
      className="relative ml-auto rounded-md bg-flow px-1.5 text-[13px] leading-5 font-semibold text-flow-ink tabular"
      aria-label={label}
    >
      {count > 99 ? "99+" : count}
    </motion.span>
  );
}

function NavItem({ item, collapsed, unread, onNavigate }: { item: NavEntry; collapsed?: boolean; unread: number; onNavigate?: () => void }) {
  const { to, label, icon: Icon } = item;
  return (
    <Tip label={label} disabled={!collapsed}>
      <NavLink
        to={to}
        onClick={onNavigate}
        aria-label={collapsed ? label : undefined}
        className={({ isActive }) =>
          cn("lit group relative flex h-10 items-center gap-3 rounded-[11px] px-3 text-[15px] text-muted transition-colors hover:text-ink", isActive && "font-medium text-ink", collapsed && "justify-center px-0")
        }
      >
        {({ isActive }) => (
          <>
            {isActive && (
              <motion.span
                layoutId="nav-active"
                transition={{ type: "spring", stiffness: 420, damping: 34 }}
                className="absolute inset-0 rounded-[11px] border border-flow/25 bg-[linear-gradient(90deg,rgb(255_85_0/0.24),rgb(255_85_0/0.05))]"
                aria-hidden
              >
                <span className="absolute inset-y-2.5 left-0 w-[3px] rounded-r-full bg-flow shadow-[0_0_14px_2px_rgb(255_106_19/0.7)]" />
              </motion.span>
            )}
            <Icon className={cn("relative size-[18px] shrink-0 transition-transform duration-300 group-hover:scale-110 group-hover:-rotate-6", isActive && "text-flow")} aria-hidden />
            {!collapsed && <span className="relative truncate">{label}</span>}
            {to === "/notifications" && <UnreadBadge count={unread} collapsed={collapsed} />}
          </>
        )}
      </NavLink>
    </Tip>
  );
}

function NavItems({ collapsed, onNavigate, id }: { collapsed?: boolean; onNavigate?: () => void; id: string }) {
  const { user } = useAuth();
  const { pathname } = useLocation();
  const unread = useUnreadCount().data ?? 0;
  const [closed, setClosed] = useState<string[]>(() => JSON.parse(localStorage.getItem("ps-nav-closed") ?? "[]") as string[]);
  const toggle = (name: string) =>
    setClosed((was) => {
      const next = was.includes(name) ? was.filter((n) => n !== name) : [...was, name];
      localStorage.setItem("ps-nav-closed", JSON.stringify(next));
      return next;
    });
  return (
    <LayoutGroup id={id}>
      <nav aria-label="Main" className="grid gap-4">
        {navFor(user?.role).map(({ name, items }) => {
          // The page you're on is never hidden inside a closed group.
          const open = collapsed || !name || !closed.includes(name) || items.some((i) => pathname.startsWith(i.to));
          return (
            <div key={name ?? items[0].to}>
              {name && !collapsed && (
                <button
                  type="button"
                  aria-expanded={open}
                  onClick={() => toggle(name)}
                  className="mb-1 flex w-full items-center justify-between rounded-md px-3 py-1 text-[13px] text-muted transition-colors hover:text-ink"
                >
                  {name}
                  <ChevronDown className={cn("size-3.5 transition-transform duration-300", !open && "-rotate-90")} aria-hidden />
                </button>
              )}
              {name && collapsed && <div className="mx-auto mb-3 h-px w-6 bg-line-strong" />}
              <AnimatePresence initial={false}>
                {open && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: "auto", opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ duration: 0.24, ease: [0.16, 1, 0.3, 1] }}
                    className="grid gap-0.5 overflow-hidden"
                  >
                    {items.map((item) => (
                      <NavItem key={item.to} item={item} collapsed={collapsed} unread={unread} onNavigate={onNavigate} />
                    ))}
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          );
        })}
      </nav>
    </LayoutGroup>
  );
}

function UserMenu({ collapsed }: { collapsed?: boolean }) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const signOut = useSignOut();
  if (!user) return null;
  return (
    <DropdownMenu>
      <DropdownTrigger className={cn("flex w-full items-center gap-3 rounded-[11px] p-2 text-left transition-colors hover:bg-surface-2", collapsed && "justify-center")} aria-label="Account menu">
        <span className="grid size-9 shrink-0 place-items-center rounded-[10px] border border-flow/40 bg-[linear-gradient(145deg,#3a1b08,#120a06)] text-sm font-semibold text-amber">{initials(user.full_name)}</span>
        {!collapsed && (
          <span className="min-w-0">
            <span className="block truncate text-sm font-medium">{user.full_name}</span>
            <span className="block truncate text-[13px] text-muted">@{user.handle}</span>
          </span>
        )}
      </DropdownTrigger>
      <DropdownContent side="top" align="start" className="w-56">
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
  const [paletteOpen, setPaletteOpen] = useState(false);
  const { pathname } = useLocation();
  const outlet = useOutlet();
  const unread = useUnreadCount().data ?? 0;
  useLiveNotifications(true);

  useEffect(() => {
    localStorage.setItem("ps-sidebar", collapsed ? "collapsed" : "open");
  }, [collapsed]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    window.scrollTo(0, 0); // newer browsers return a promise here, which an effect must not
  }, [pathname]);

  return (
    <div className="min-h-dvh">
      <Ambient />
      <a href="#main" className="sr-only z-50 rounded bg-surface px-3 py-2 focus:not-sr-only focus:fixed focus:top-3 focus:left-3">
        Skip to content
      </a>

      {/* Desktop sidebar */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-30 hidden flex-col border-r border-line bg-[linear-gradient(180deg,#100f0e,#090909)] transition-[width] duration-300 ease-[cubic-bezier(.16,1,.3,1)] lg:flex",
          collapsed ? "w-[76px]" : "w-[248px]",
        )}
      >
        <div className={cn("flex h-[68px] shrink-0 items-center justify-between px-4", collapsed && "justify-center px-0")}>
          <Link to="/dashboard" aria-label="PayStream AI dashboard">
            <Logo compact={collapsed} />
          </Link>
        </div>
        <div className="px-3 pb-3">
          <Tip label="Search and commands" disabled={!collapsed}>
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              aria-label="Search and commands"
              className={cn(
                "flex h-10 w-full items-center gap-2.5 rounded-[11px] border border-line-strong bg-void px-3 text-sm text-muted shadow-[inset_0_2px_6px_rgb(0_0_0/0.5)] transition-colors hover:border-flow/50 hover:text-ink",
                collapsed && "justify-center px-0",
              )}
            >
              <Search className="size-4" aria-hidden />
              {!collapsed && (
                <>
                  Search
                  <kbd className="ml-auto rounded border border-line-strong bg-surface-2 px-1.5 font-sans text-[13px]">{MOD} K</kbd>
                </>
              )}
            </button>
          </Tip>
        </div>
        <div className="flex-1 overflow-x-hidden overflow-y-auto px-3 py-1">
          <NavItems collapsed={collapsed} id="side" />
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
            {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
            {!collapsed && "Collapse"}
          </Button>
        </div>
      </aside>

      {/* Mobile top bar */}
      <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-line bg-void/85 px-3 backdrop-blur-md lg:hidden">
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
              <NavItems onNavigate={() => setMenuOpen(false)} id="sheet" />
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
          <Button variant="quiet" size="icon" aria-label="Search and commands" onClick={() => setPaletteOpen(true)}>
            <Search />
          </Button>
          <Button asChild variant="quiet" size="icon" aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}>
            <Link to="/notifications" className="relative">
              <Bell />
              {unread > 0 && <span className="absolute top-2 right-2 size-2 rounded-full bg-flow" aria-hidden />}
            </Link>
          </Button>
        </div>
      </header>

      <main id="main" className={cn("transition-[padding] duration-300 ease-[cubic-bezier(.16,1,.3,1)]", collapsed ? "lg:pl-[76px]" : "lg:pl-[248px]")}>
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={pathname}
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8, transition: { duration: 0.12 } }}
            transition={{ duration: 0.32, ease: [0.16, 1, 0.3, 1] }}
            className="mx-auto w-full max-w-[1320px] px-4 py-6 sm:px-6 lg:px-9 lg:py-9"
          >
            {outlet}
          </motion.div>
        </AnimatePresence>
      </main>

      {paletteOpen && (
        <Suspense fallback={null}>
          <CommandPalette onClose={() => setPaletteOpen(false)} />
        </Suspense>
      )}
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
