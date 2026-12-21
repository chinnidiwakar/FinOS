"""
Gmail API client — thin wrapper over googleapiclient for the email ingest pipeline.

Authentication: OAuth 2.0 refresh token (user-consent flow, scope: gmail.modify).
Run scripts/gmail_authorize.py once to obtain the refresh token; store it in
GMAIL_REFRESH_TOKEN env var (VPS: infra/sops secret).

Key behaviours:
  - Lazy-builds the service on first use; safe to construct at import time.
  - All message bodies are fetched as raw RFC822 (base64url) so the email parser
    gets the full MIME tree including attachments.
  - Labels are created idempotently — existing labels are reused.
  - All .execute() calls run in asyncio.to_thread() so the async event loop is
    never blocked by Google's synchronous HTTP client.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from functools import cached_property

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
PROCESSED_LABEL = "finos/ok"
ERROR_LABEL = "finos/fail"


class GmailMessageNotFound(Exception):
    """Raised when Gmail reports a message no longer exists (HTTP 404)."""


class GmailClient:
    """
    Thin Gmail API wrapper.  Construct once and reuse for the lifetime of an
    APScheduler job run.
    """

    def __init__(self, client_id: str, client_secret: str, refresh_token: str, user: str = "me") -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._user = user
        self._label_cache: dict[str, str] = {}   # name → id

    @cached_property
    def _service(self):
        creds = Credentials(
            token=None,
            refresh_token=self._refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=self._client_id,
            client_secret=self._client_secret,
            scopes=SCOPES,
        )
        return build("gmail", "v1", credentials=creds, cache_discovery=False)

    # ── Account profile ─────────────────────────────────────────────────────────

    async def get_profile_email(self) -> str | None:
        """Return the connected mailbox's email address (users.getProfile)."""
        try:
            resp = await asyncio.to_thread(
                self._service.users().getProfile(userId=self._user).execute
            )
            return resp.get("emailAddress")
        except HttpError as e:
            logger.error("gmail: getProfile failed: %s", e)
            return None

    # ── Message listing ───────────────────────────────────────────────────────

    async def list_new(self, query: str = "", max_results: int = 100) -> list[str]:
        """
        Return message IDs matching query.  Defaults to a reasonable limit so a
        single poll run is bounded.  Caller paginates if needed.
        """
        try:
            resp = await asyncio.to_thread(
                self._service.users()
                .messages()
                .list(userId=self._user, q=query, maxResults=max_results)
                .execute
            )
            return [m["id"] for m in resp.get("messages", [])]
        except HttpError as e:
            logger.error("gmail: list_new failed: %s", e)
            return []

    # ── Message fetching ──────────────────────────────────────────────────────

    async def get_raw(self, msg_id: str) -> bytes | None:
        """
        Fetch a message as raw RFC822 bytes.  Returns None on error.
        """
        try:
            resp = await asyncio.to_thread(
                self._service.users()
                .messages()
                .get(userId=self._user, id=msg_id, format="raw")
                .execute
            )
            raw_b64 = resp.get("raw", "")
            return base64.urlsafe_b64decode(raw_b64 + "==")  # pad if needed
        except HttpError as e:
            if getattr(e, "resp", None) is not None and e.resp.status == 404:
                logger.info("gmail: get_raw(%s) returned 404 (deleted in Gmail)", msg_id)
                raise GmailMessageNotFound(msg_id) from e
            logger.error("gmail: get_raw(%s) failed: %s", msg_id, e)
            return None

    async def get_attachment(self, msg_id: str, attachment_id: str) -> bytes | None:
        """Fetch a message attachment by its partId. Returns raw bytes or None."""
        try:
            resp = await asyncio.to_thread(
                self._service.users()
                .messages()
                .attachments()
                .get(userId=self._user, messageId=msg_id, id=attachment_id)
                .execute
            )
            data = resp.get("data", "")
            return base64.urlsafe_b64decode(data + "==")
        except HttpError as e:
            logger.error("gmail: get_attachment(%s, %s) failed: %s", msg_id, attachment_id, e)
            return None

    async def send_message(
        self,
        to: str,
        subject: str,
        body: str,
        from_email: str | None = None,
    ) -> None:
        """Send a plain-text email from the authenticated Gmail account."""
        from email.mime.text import MIMEText

        msg = MIMEText(body, "plain")
        msg["To"] = to
        msg["Subject"] = subject
        if from_email:
            msg["From"] = from_email

        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        await asyncio.to_thread(
            self._service.users()
            .messages()
            .send(userId=self._user, body={"raw": raw})
            .execute
        )

    # ── Label management ──────────────────────────────────────────────────────

    async def ensure_label(self, name: str) -> str:
        """
        Return the label ID for `name`, creating it if absent.
        Results are cached in-process — safe because label IDs don't change.
        """
        if name in self._label_cache:
            return self._label_cache[name]

        try:
            resp = await asyncio.to_thread(
                self._service.users().labels().list(userId=self._user).execute
            )
            for lbl in resp.get("labels", []):
                self._label_cache[lbl["name"]] = lbl["id"]
        except HttpError as e:
            logger.error("gmail: labels.list failed: %s", e)

        if name in self._label_cache:
            return self._label_cache[name]

        # Create it
        try:
            created = await asyncio.to_thread(
                self._service.users()
                .labels()
                .create(userId=self._user, body={"name": name})
                .execute
            )
            lbl_id = created["id"]
            self._label_cache[name] = lbl_id
            return lbl_id
        except HttpError as e:
            logger.error("gmail: labels.create(%s) failed: %s", name, e)
            return ""

    async def add_label(self, msg_id: str, label_name: str) -> None:
        """Apply a label to a message.  Creates the label if it doesn't exist."""
        lbl_id = await self.ensure_label(label_name)
        if not lbl_id:
            return
        try:
            await asyncio.to_thread(
                self._service.users().messages().modify(
                    userId=self._user,
                    id=msg_id,
                    body={"addLabelIds": [lbl_id]},
                ).execute
            )
        except HttpError as e:
            logger.error("gmail: add_label(%s, %s) failed: %s", msg_id, label_name, e)

    async def remove_label(self, msg_id: str, label_name: str) -> None:
        if label_name not in self._label_cache:
            try:
                resp = await asyncio.to_thread(
                    self._service.users().labels().list(userId=self._user).execute
                )
                for lbl in resp.get("labels", []):
                    self._label_cache[lbl["name"]] = lbl["id"]
            except HttpError as e:
                logger.error("gmail: labels.list failed: %s", e)
                return
        lbl_id = self._label_cache.get(label_name)
        if not lbl_id:
            return
        try:
            await asyncio.to_thread(
                self._service.users().messages().modify(
                    userId=self._user,
                    id=msg_id,
                    body={"removeLabelIds": [lbl_id]},
                ).execute
            )
        except HttpError as e:
            logger.error("gmail: remove_label(%s, %s) failed: %s", msg_id, label_name, e)


def build_client_from_settings() -> GmailClient | None:
    """
    Build a GmailClient from app settings.  Returns None if credentials are
    not configured (e.g. local dev without Gmail creds) — callers should
    treat None as "feature disabled".
    """
    from api.core.config import settings
    if not (settings.gmail_client_id and settings.gmail_client_secret and settings.gmail_refresh_token):
        return None
    return GmailClient(
        client_id=settings.gmail_client_id,
        client_secret=settings.gmail_client_secret,
        refresh_token=settings.gmail_refresh_token,
        user=settings.gmail_user or "me",
    )
