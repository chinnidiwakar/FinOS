import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from api.models.audit import AuditEvent


async def log_mcp_call(
    session: AsyncSession, person_id: uuid.UUID, method: str, path: str
) -> None:
    """One row per request authenticated via an MCP bearer token — the only
    way to notice an agent asking something unexpected. Commits immediately
    (fire-and-forget from the caller's perspective, same as the SMS/email
    ingest logs)."""
    session.add(
        AuditEvent(
            id=uuid.uuid4(),
            event_type="mcp_call",
            entity_type="request",
            entity_id=None,
            person_id=person_id,
            actor="mcp",
            payload={"method": method, "path": path},
        )
    )
    await session.commit()
