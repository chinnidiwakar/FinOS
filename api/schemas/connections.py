from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class ConnectionRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    provider: str
    external_account: str | None = None
    status: str = "active"
    auto_sync: bool = True
    last_synced_at: datetime | None = None
    last_error: str | None = None


class ProviderCard(BaseModel):
    """A connectable provider plus this person's existing connections to it."""
    key: str
    display_name: str
    description: str
    configured: bool          # OAuth client id/secret present on the server
    connections: list[ConnectionRead] = []


class ConnectionsResponse(BaseModel):
    providers: list[ProviderCard]


class AutoSyncUpdate(BaseModel):
    auto_sync: bool


class EmailMessageRead(BaseModel):
    """A single email the poller has touched — for the ingest activity log."""
    gmail_msg_id: str
    status: str
    sender: str | None = None
    subject: str | None = None
    error: str | None = None
    txn_id: UUID | None = None
    received_at: datetime | None = None
    processed_at: datetime | None = None
