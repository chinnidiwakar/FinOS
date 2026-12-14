import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        ],
      },
    ];
  },
  async rewrites() {
    const apiUrl = process.env.API_URL ?? "http://127.0.0.1:8000";
    const mcpOauthUrl = process.env.MCP_OAUTH_URL ?? "http://127.0.0.1:8010";
    return [
      {
        source: "/api/:path*",
        destination: `${apiUrl}/:path*`,
      },
      // Direct /v1/* proxy for the mobile app (Ktor calls /v1/* directly;
      // /api/* is for web browser calls which include the Next.js proxy prefix).
      {
        source: "/v1/:path*",
        destination: `${apiUrl}/v1/:path*`,
      },
      // Phase 1 remote MCP connector (docs/ctx/mcp.md) — proxied straight
      // through to the mcp-oauth sidecar, same pattern as /api/:path* above.
      { source: "/mcp", destination: `${mcpOauthUrl}/mcp` },
      {
        source: "/.well-known/oauth-authorization-server",
        destination: `${mcpOauthUrl}/.well-known/oauth-authorization-server`,
      },
      // RFC 9728 protected-resource metadata — the *actual* discovery entry
      // point a remote MCP client follows from the 401 WWW-Authenticate hint
      // on /mcp. Both the resource-suffixed and bare paths are proxied since
      // a client may probe either.
      {
        source: "/.well-known/oauth-protected-resource/mcp",
        destination: `${mcpOauthUrl}/.well-known/oauth-protected-resource/mcp`,
      },
      {
        source: "/.well-known/oauth-protected-resource",
        destination: `${mcpOauthUrl}/.well-known/oauth-protected-resource`,
      },
      // The mcp SDK's create_auth_routes() hardcodes these four paths
      // relative to AuthSettings.issuer_url (mcp/server/auth/routes.py —
      // AUTHORIZATION_PATH/TOKEN_PATH/REGISTRATION_PATH/REVOCATION_PATH are
      // module constants, not configurable), and issuer_url is the bare
      // public origin here — so these are reserved at domain root. Verified
      // no existing FinOS route uses any of these names.
      { source: "/authorize", destination: `${mcpOauthUrl}/authorize` },
      { source: "/token", destination: `${mcpOauthUrl}/token` },
      { source: "/register", destination: `${mcpOauthUrl}/register` },
      { source: "/revoke", destination: `${mcpOauthUrl}/revoke` },
    ];
  },
};

export default nextConfig;
