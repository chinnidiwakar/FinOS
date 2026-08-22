import { cookies } from "next/headers";
import { buildApi } from "@/lib/api";

const BASE_SERVER = `${process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000"}/v1`;

async function getSessionCookie(): Promise<string | undefined> {
  const cookieStore = await cookies();
  return cookieStore.get("finos_session")?.value;
}

export async function getServerApi() {
  const sessionCookie = await getSessionCookie();
  return buildApi({ sessionCookie });
}

export interface MeData {
  id:        string;
  name:      string;
  email:     string | null;
  role:      string;
  is_active: boolean;
}

async function fetchMe(sessionCookie: string): Promise<MeData | null> {
  try {
    const res = await fetch(`${BASE_SERVER}/auth/me`, {
      headers: { Cookie: `finos_session=${sessionCookie}` },
      cache: "no-store",
    });
    return res.ok ? res.json() : null;
  } catch { return null; }
}

export async function getServerMe(): Promise<MeData | null> {
  const sc = await getSessionCookie();
  if (!sc) return null;
  return fetchMe(sc);
}

export async function getServerPersonId(): Promise<string | undefined> {
  return (await getServerMe())?.id;
}

/**
 * Validate the current session server-side.
 * - "ok":          session is valid
 * - "expired":     cookie present but rejected by the API (401) → must re-login
 * - "no-session":  no cookie at all (middleware normally handles this)
 * - "unreachable": API could not be reached (network error) — distinct from
 *                  an expired session so we don't log the user out on a blip
 */
export async function getServerSessionStatus(): Promise<
  "ok" | "expired" | "no-session" | "unreachable"
> {
  const sc = await getSessionCookie();
  if (!sc) return "no-session";
  try {
    const res = await fetch(`${BASE_SERVER}/auth/me`, {
      headers: { Cookie: `finos_session=${sc}` },
      cache: "no-store",
    });
    // /auth/me returns 200 with a `null` body when the session is invalid
    // (it does not 401), so an expired session must be detected from the body.
    if (res.ok) {
      const me = await res.json();
      return me ? "ok" : "expired";
    }
    if (res.status === 401 || res.status === 403) return "expired";
    // Other non-OK statuses (5xx etc.) — treat as a reachable but unhealthy API,
    // not an expired session.
    return "unreachable";
  } catch {
    return "unreachable";
  }
}
