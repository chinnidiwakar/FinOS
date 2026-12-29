from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    redis_url: str
    secret_key: str
    # Fernet key for encrypting OAuth tokens at rest (api/core/crypto.py).
    # Generate: python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_key: str = ""
    debug: bool = False
    default_person_name: str = "Owner"

    # Optional comma-separated list of additional allowed CORS origins
    cors_origins: str = ""

    # Comma-separated list of reverse-proxy IPs / CIDRs that are trusted to
    # supply X-Forwarded-For / X-Real-IP. Requests arriving directly from any
    # other peer have their forwarding headers ignored (prevents spoofing).
    # Example: "10.0.0.0/8,172.16.0.0/12,::1/128"
    trusted_proxies: str = ""

    # Rate limiter storage backend. Empty = reuse REDIS_URL (shared across
    # workers). "memory://" is accepted for single-process tests/dev.
    rate_limit_storage_uri: str = ""

    # Shared secret for SMS/email ingest endpoint (Android app → FinOS)
    # Generate: python3 -c "import secrets; print(secrets.token_urlsafe(32))"
    sms_ingest_api_key: str = ""

    # Self-serve signup gate: users must supply this code when creating an account.
    # Empty string = signup disabled entirely.
    # Generate: python3 -c "import secrets; print(secrets.token_urlsafe(16))"
    signup_code: str = ""

    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    google_service_account_json: str = ""
    google_spreadsheet_id: str = ""

    # Gmail OAuth — run scripts/gmail_authorize.py once to obtain the refresh token.
    # Scope: gmail.modify (read + label). Personal Gmail requires user-consent OAuth.
    # LEGACY: global single-mailbox creds. Per-profile connections (the connections
    # table) supersede these — kept only for the one-time seed migration/back-compat.
    gmail_client_id: str = ""
    gmail_client_secret: str = ""
    gmail_refresh_token: str = ""
    gmail_user: str = ""          # mailbox address, e.g. you@gmail.com

    # Google OAuth app for per-profile connections (Connections page).
    # Must be a "Web application" OAuth client with the callback redirect URIs
    # registered (see docs/ctx/connections.md). Defaults to the gmail_* values
    # since it's the same Google Cloud project.
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""

    # IndMoney MCP OAuth client (per-profile connections). Registered once via
    # RFC 7591 dynamic client registration against https://mcp.indmoney.com/register
    # (see docs/ctx/connections.md) — a single app-wide client, same role as
    # google_oauth_client_id/secret above, not per-connection.
    indmoney_oauth_client_id: str = ""
    indmoney_oauth_client_secret: str = ""

    # Public origin the browser hits — used to build OAuth redirect_uri and the
    # post-callback web redirect. Prod: https://finos.example.com
    public_base_url: str = "http://localhost:3000"

    # Private local directory for uploaded policy documents (never served publicly).
    documents_dir: str = "/app/data/documents"

    # Optional Web Push (VAPID) keys for browser push notifications.
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = ""

    @model_validator(mode="after")
    def _default_google_oauth(self) -> "Settings":
        self.public_base_url = self.public_base_url.rstrip("/")
        if not self.google_oauth_client_id:
            self.google_oauth_client_id = self.gmail_client_id
        if not self.google_oauth_client_secret:
            self.google_oauth_client_secret = self.gmail_client_secret
        if not self.rate_limit_storage_uri:
            self.rate_limit_storage_uri = self.redis_url
        return self


settings = Settings()
