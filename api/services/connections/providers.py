"""
Connectable service provider registry.

Each Provider describes how to run the OAuth Authorization-Code flow for one
external service and what capability it unlocks in FinOS. Adding a new provider
(Groww, IndMoney, Dropbox, …) is ideally just a new entry here plus a capability
handler — the routes, repo, storage, and UI are generic.

Google/Gmail: capability "gmail_ingest" — api/services/email_ingest.py iterates
active google connections.

IndMoney: capability "indmoney_networth_sync" — api/services/
indmoney_networth_sync.py iterates active indmoney connections to sync US
stock holdings. Uses RFC 7591 dynamic client registration (client_id/secret
minted once via POST https://mcp.indmoney.com/register, stored as env vars —
same role as google_oauth_client_id/secret, see docs/ctx/connections.md) and
PKCE (use_pkce=True), unlike Google's plain confidential-client flow.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from api.core.config import settings


@dataclass(frozen=True)
class Provider:
    key: str                      # stable id, e.g. "google"
    display_name: str             # shown in the UI
    description: str              # shown in the UI card
    auth_uri: str                 # OAuth consent endpoint
    token_uri: str                # token exchange endpoint
    revoke_uri: str               # token revocation endpoint
    scopes: list[str]             # requested OAuth scopes
    capability: str               # what this connection enables, e.g. "gmail_ingest"
    extra_auth_params: dict[str, str] = field(default_factory=dict)
    use_pkce: bool = False        # RFC 7636 S256 — required by some providers (e.g. IndMoney)

    def client_id(self) -> str:
        return _CLIENT_CREDS[self.key][0]()

    def client_secret(self) -> str:
        return _CLIENT_CREDS[self.key][1]()

    def is_configured(self) -> bool:
        return bool(self.client_id() and self.client_secret())


# Per-provider accessors for client id/secret (kept out of the frozen dataclass
# so secrets are read lazily from settings, never baked into the registry).
_CLIENT_CREDS = {
    "google": (
        lambda: settings.google_oauth_client_id,
        lambda: settings.google_oauth_client_secret,
    ),
    "indmoney": (
        lambda: settings.indmoney_oauth_client_id,
        lambda: settings.indmoney_oauth_client_secret,
    ),
}


PROVIDERS: dict[str, Provider] = {
    "google": Provider(
        key="google",
        display_name="Google",
        description="Connect your Google account so bank transaction emails "
        "auto-sync into your transactions.",
        auth_uri="https://accounts.google.com/o/oauth2/v2/auth",
        token_uri="https://oauth2.googleapis.com/token",
        revoke_uri="https://oauth2.googleapis.com/revoke",
        scopes=[
            "https://www.googleapis.com/auth/gmail.modify",
            "openid",
            "email",
        ],
        capability="gmail_ingest",
        # offline + consent → always returns a refresh_token on (re)consent.
        extra_auth_params={
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
        },
    ),
    "indmoney": Provider(
        key="indmoney",
        display_name="IndMoney",
        description="Connect IndMoney so your US stock holdings auto-sync daily.",
        auth_uri="https://mcp.indmoney.com/authorize",
        token_uri="https://mcp.indmoney.com/token",
        revoke_uri="https://mcp.indmoney.com/revoke",
        scopes=["portfolio:read"],
        capability="indmoney_networth_sync",
        use_pkce=True,
    ),
}


def get_provider(key: str) -> Provider | None:
    return PROVIDERS.get(key)


def list_providers() -> list[Provider]:
    return list(PROVIDERS.values())
