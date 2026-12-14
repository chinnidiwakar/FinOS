import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// Called by the client-side 401 handler in lib/api/index.ts when a session
// expires. We can't delete httpOnly cookies from JS, so we route through here
// first: delete the cookie, then send the browser to /login.
export async function GET(request: NextRequest) {
  const rawFrom = request.nextUrl.searchParams.get("from") ?? "/dashboard";
  const from = rawFrom.startsWith("/") && !rawFrom.startsWith("//") ? rawFrom : "/dashboard";

  // Derive origin safely: prefer PUBLIC_BASE_URL if configured, otherwise use
  // the Host header (nginx sets Host $host; never trust arbitrary X-Forwarded-Host).
  let origin: string;
  if (process.env.PUBLIC_BASE_URL) {
    origin = new URL(process.env.PUBLIC_BASE_URL).origin;
  } else {
    const rawProto = request.headers.get("x-forwarded-proto") ?? request.nextUrl.protocol.replace(":", "");
    const proto = rawProto === "https" ? "https" : "http";
    const host = request.headers.get("host") ?? request.nextUrl.host;
    origin = `${proto}://${host}`;
  }

  const loginUrl = new URL(
    `/login?from=${encodeURIComponent(from)}&reason=session_expired`,
    origin,
  );
  const res = NextResponse.redirect(loginUrl);
  res.cookies.delete("finos_session");
  return res;
}
