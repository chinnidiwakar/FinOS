import { redirect } from "next/navigation";
import { headers } from "next/headers";
import { Sidebar, MobileNav, MobileTabBar } from "@/components/sidebar";
import { getServerSessionStatus } from "@/lib/api/server";
import { Toaster } from "@/components/ui/sonner";

// Every route under this group is an authenticated app page — the sidebar
// shell and the session-expiry check both apply unconditionally. Being its
// own route group (rather than a pathname check in the root layout) means
// Next.js treats crossing into/out of this layout as a real layout-tree
// change, so it re-renders correctly on client-side navigation too — a
// pathname-header check in the root layout would not (root layouts persist
// across soft navigation, so a Link from the public "/" landing page into
// here rendered the dashboard with no sidebar until this was split out).
export default async function AppLayout({ children }: { children: React.ReactNode }) {
  // A stale cookie (session expired in Redis) still passes middleware's
  // cookie-presence check. Validate it here so an expired session bounces to
  // login via force-logout (which clears the cookie to avoid a redirect
  // loop) instead of every page rendering a false "API down" error.
  const status = await getServerSessionStatus();
  if (status === "expired" || status === "no-session") {
    const hdrs = await headers();
    const pathname = hdrs.get("x-pathname") ?? hdrs.get("x-invoke-path") ?? "/dashboard";
    redirect(`/api/auth/force-logout?from=${encodeURIComponent(pathname)}`);
  }

  return (
    <div className="flex h-screen overflow-hidden">
      <Sidebar />
      <div className="flex flex-1 flex-col overflow-hidden">
        <header className="md:hidden flex items-center gap-3 border-b bg-card px-4 py-3 shrink-0">
          <MobileNav />
          <span className="text-base font-bold tracking-tight text-primary">FinOS</span>
        </header>
        {/* pb-24 on mobile clears the fixed bottom tab bar */}
        <main className="flex-1 overflow-y-auto p-4 pb-24 md:p-6 md:pb-6">
          {children}
        </main>
        <MobileTabBar />
      </div>
      <Toaster />
    </div>
  );
}
