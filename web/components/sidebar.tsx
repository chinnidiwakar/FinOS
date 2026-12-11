"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, useEffect, Suspense } from "react";
import {
  LayoutDashboard, CreditCard, Upload, ArrowLeftRight,
  Tag, BarChart2, TrendingUp, Landmark, Coins,
  Menu, ChevronRight, LogOut, Settings, Plug, Activity, CalendarClock, Repeat, PiggyBank, Scale, Users, Shield,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Sheet, SheetContent, SheetTrigger } from "@/components/ui/sheet";
import { ThemeToggle } from "@/components/theme-toggle";

// Task-oriented groups. The same top-level split drives the mobile bottom tab
// bar (see MobileTabBar) so web and mobile navigation stay one mental model.
// The Stocks/ETFs/MF/US Stocks entries deliberately do NOT appear here — they
// are on-page tabs of /investments, not separate destinations.
type NavItem = { href: string; label: string; icon: typeof LayoutDashboard };

const navGroups: { label: string | null; items: NavItem[] }[] = [
  {
    label: null,
    items: [{ href: "/dashboard", label: "Dashboard", icon: LayoutDashboard }],
  },
  {
    label: "Money",
    items: [
      { href: "/transactions",   label: "Transactions",   icon: ArrowLeftRight },
      { href: "/counterparties", label: "Counterparties", icon: Users },
      { href: "/spend",          label: "Spend Analysis", icon: BarChart2 },
      { href: "/reconciliation", label: "Reconciliation", icon: Scale },
    ],
  },
  {
    label: "Plan",
    items: [
      { href: "/bills",     label: "Bills",     icon: CalendarClock },
      { href: "/insurance", label: "Insurance", icon: Shield },
      { href: "/recurring", label: "Recurring", icon: Repeat },
    ],
  },
  {
    label: "Wealth",
    items: [
      { href: "/net-worth",        label: "Net Worth",   icon: PiggyBank },
      { href: "/investments",      label: "Investments", icon: TrendingUp },
      { href: "/investments/ppf",  label: "PPF",         icon: Landmark },
      { href: "/investments/nps",  label: "NPS",         icon: Landmark },
      { href: "/investments/gold", label: "Gold",        icon: Coins },
      { href: "/accounts",         label: "Accounts",    icon: CreditCard },
    ],
  },
  {
    label: "System",
    items: [
      { href: "/upload",     label: "Upload",     icon: Upload },
      { href: "/categories", label: "Categories", icon: Tag },
    ],
  },
];

function LogoutButton() {
  const router = useRouter();
  async function logout() {
    await fetch("/api/v1/auth/logout", { method: "POST" });
    router.push("/login");
    router.refresh();
  }
  return (
    <button
      onClick={logout}
      className="flex w-full items-center gap-3 rounded-md px-3 py-2 text-sm font-medium text-muted-foreground hover:bg-accent hover:text-accent-foreground transition-colors"
    >
      <LogOut className="h-4 w-4 shrink-0" />Logout
    </button>
  );
}

function ProfileIndicator() {
  const [label, setLabel] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/v1/auth/me")
      .then(r => r.ok ? r.json() : null)
      .then((data: { name?: string } | null) => {
        if (data?.name) setLabel(data.name);
      })
      .catch(() => {});
  }, []);

  if (!label) return null;
  return (
    <Link href="/settings" className="mt-1 flex items-center justify-between rounded-md px-2 py-1.5 text-xs text-muted-foreground hover:bg-accent transition-colors border border-input">
      <div className="flex items-center gap-1.5 min-w-0">
        <div className="h-4 w-4 rounded-full bg-primary/10 text-primary flex items-center justify-center text-[9px] font-bold shrink-0">
          {label.charAt(0).toUpperCase()}
        </div>
        <span className="truncate">{label}</span>
      </div>
      <ChevronRight className="h-3 w-3 shrink-0 opacity-50" />
    </Link>
  );
}

function NavContent({ onNavigate }: { onNavigate?: () => void }) {
  const path = usePathname();

  // Prefix-aware active state so sub-routes light up their parent entry
  // (/investments/ppf → "PPF", not nothing). Exact match wins over prefix, and
  // the longest matching href wins so /investments/ppf doesn't also highlight
  // the /investments parent. Previously any nested route left the sidebar with
  // no item highlighted at all.
  const allHrefs = [
    ...navGroups.flatMap(g => g.items.map(i => i.href)),
    "/activity", "/connections", "/settings",
  ];
  const activeHref = allHrefs
    .filter(h => path === h || path.startsWith(h + "/"))
    .sort((a, b) => b.length - a.length)[0] ?? null;

  return (
    <div className="flex flex-col h-full px-3 py-4">
      <div className="mb-4 px-3">
        <span className="font-display text-lg font-bold tracking-tight">Fin<span className="text-primary">OS</span></span>
        <p className="text-xs text-muted-foreground">Personal Finance</p>
        <ProfileIndicator />
      </div>

      <nav className="flex flex-col gap-1 flex-1 overflow-y-auto">
        {navGroups.map((group, gi) => (
          <div key={group.label ?? "top"} className={gi > 0 ? "mt-2 pt-2 border-t" : undefined}>
            {group.label && (
              <p className="px-3 pb-1 text-[10px] font-semibold text-muted-foreground uppercase tracking-widest">{group.label}</p>
            )}
            {group.items.map(({ href, label, icon: Icon }) => (
              <Link key={href} href={href} onClick={onNavigate}
                className={cn("flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors hover:bg-accent hover:text-accent-foreground",
                  activeHref === href ? "bg-accent text-accent-foreground" : "text-muted-foreground")}>
                <Icon className="h-4 w-4 shrink-0" />{label}
              </Link>
            ))}
          </div>
        ))}

        <div className="mt-auto pt-2 border-t space-y-0.5">
          <Link href="/activity" onClick={onNavigate}
            className={cn("flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors hover:bg-accent hover:text-accent-foreground",
              path === "/activity" ? "bg-accent text-accent-foreground" : "text-muted-foreground")}>
            <Activity className="h-4 w-4 shrink-0" />Activity
          </Link>
          <Link href="/connections" onClick={onNavigate}
            className={cn("flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors hover:bg-accent hover:text-accent-foreground",
              path === "/connections" ? "bg-accent text-accent-foreground" : "text-muted-foreground")}>
            <Plug className="h-4 w-4 shrink-0" />Connections
          </Link>
          <Link href="/settings" onClick={onNavigate}
            className={cn("flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors hover:bg-accent hover:text-accent-foreground",
              path === "/settings" ? "bg-accent text-accent-foreground" : "text-muted-foreground")}>
            <Settings className="h-4 w-4 shrink-0" />Settings
          </Link>
          <ThemeToggle />
          <LogoutButton />
        </div>
      </nav>
    </div>
  );
}

export function Sidebar() {
  return (
    <aside className="hidden md:flex h-screen w-56 flex-col border-r bg-card shrink-0">
      <Suspense fallback={null}>
        <NavContent />
      </Suspense>
    </aside>
  );
}

export function MobileNav() {
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <button className="md:hidden p-2 rounded-md hover:bg-muted transition-colors">
          <Menu className="h-5 w-5" /><span className="sr-only">Open menu</span>
        </button>
      </SheetTrigger>
      <SheetContent>
        <Suspense fallback={null}>
          <NavContent onNavigate={() => setOpen(false)} />
        </Suspense>
      </SheetContent>
    </Sheet>
  );
}

// The 5 highest-frequency destinations, one per nav group — everything else
// stays reachable via the header hamburger (MobileNav). Mirrors navGroups so
// mobile and desktop share one mental model.
const tabBarItems: NavItem[] = [
  { href: "/dashboard",    label: "Home",   icon: LayoutDashboard },
  { href: "/transactions", label: "Txns",   icon: ArrowLeftRight },
  { href: "/spend",        label: "Spend",  icon: BarChart2 },
  { href: "/bills",        label: "Bills",  icon: CalendarClock },
  { href: "/net-worth",    label: "Wealth", icon: PiggyBank },
];

export function MobileTabBar() {
  const path = usePathname();
  return (
    <nav className="md:hidden fixed inset-x-0 bottom-0 z-40 border-t bg-card pb-[env(safe-area-inset-bottom)]">
      <div className="grid grid-cols-5">
        {tabBarItems.map(({ href, label, icon: Icon }) => {
          const active = path.startsWith(href);
          return (
            <Link key={href} href={href}
              className={cn(
                "flex flex-col items-center gap-0.5 py-2 min-h-[52px] justify-center text-[10px] font-medium transition-colors",
                active ? "text-primary" : "text-muted-foreground hover:text-foreground",
              )}>
              <Icon className="h-5 w-5" />
              {label}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
