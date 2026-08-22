import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

const PUBLIC_PATHS = ["/login", "/signup"];

// Pages served to everyone regardless of session, in either direction — no
// redirect to /login when logged out, no redirect to /dashboard when logged
// in. "/" already worked this way (it renders its own CTA based on login
// state); /privacy and /terms join it because they're legal pages a visitor
// (or Google's OAuth-verification reviewer) must reach with no session at
// all, and a logged-in user must also be able to open without getting
// bounced away.
const PUBLIC_ALWAYS = ["/", "/privacy", "/terms"];

// Assets the browser/OS fetches without caring about a session: the PWA
// manifest and app icons. These must never bounce to /login (an install
// prompt or home-screen icon fetch carries no auth intent), and unlike
// PUBLIC_PATHS they must not redirect logged-in users to "/" either.
const PUBLIC_ASSETS = ["/manifest.webmanifest", "/icons/", "/icon.png", "/apple-icon.png"];

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const session = request.cookies.get("finos_session")?.value;

  if (PUBLIC_ASSETS.some(p => pathname.startsWith(p))) {
    return NextResponse.next();
  }

  if (PUBLIC_ALWAYS.includes(pathname)) {
    const res = NextResponse.next();
    res.headers.set("x-pathname", pathname);
    return res;
  }

  const isPublic = PUBLIC_PATHS.some(p => pathname.startsWith(p));

  if (isPublic) {
    if (session) return NextResponse.redirect(new URL("/dashboard", request.url));
    const res = NextResponse.next();
    res.headers.set("x-pathname", pathname);
    return res;
  }

  if (!session) {
    const loginUrl = new URL("/login", request.url);
    loginUrl.searchParams.set("from", pathname);
    return NextResponse.redirect(loginUrl);
  }

  const res = NextResponse.next();
  res.headers.set("x-pathname", pathname);
  return res;
}

export const config = {
  matcher: [
    // Skip Next.js internals, static files, API proxy routes (/api/*), and
    // the Phase 1 remote MCP connector surface (/mcp, /.well-known/*, and
    // the OAuth protocol endpoints the mcp SDK hardcodes at domain root —
    // /authorize, /token, /register, /revoke, see next.config.ts) — those
    // are hit by claude.ai's backend with no session cookie and must get
    // the sidecar's real JSON/OAuth response via next.config.ts's
    // rewrites(), not this middleware's login redirect. Each is anchored
    // with `$` so it matches only the exact path, not e.g. /mcp-connect
    // (the consent page), which still needs normal session-cookie protection.
    "/((?!_next/static|_next/image|favicon.ico|api/|v1/|mcp$|authorize$|token$|register$|revoke$|\\.well-known/).*)",
  ],
};
