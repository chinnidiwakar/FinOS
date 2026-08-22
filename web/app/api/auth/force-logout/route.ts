import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// Called by the client-side 401 handler in lib/api/index.ts when a session
// expires. We can't delete httpOnly cookies from JS, so we route through here
// first: delete the cookie, then send the browser to /login.
export async function GET(request: NextRequest) {
  const from = request.nextUrl.searchParams.get("from") ?? "/dashboard";
  // Self-hosted Next.js Route Handlers (unlike middleware) don't reliably
  // derive request.url's origin from the incoming Host header behind a
  // reverse proxy — it was falling back to http://localhost:3000 in prod,
  // bouncing every expired-session redirect to the wrong host. Build the
  // origin from the actual proxy headers instead (nginx forwards both).
  const proto = request.headers.get("x-forwarded-proto") ?? request.nextUrl.protocol.replace(":", "");
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host") ?? request.nextUrl.host;
  const loginUrl = new URL(
    `/login?from=${encodeURIComponent(from)}&reason=session_expired`,
    `${proto}://${host}`,
  );
  const res = NextResponse.redirect(loginUrl);
  res.cookies.delete("finos_session");
  return res;
}
