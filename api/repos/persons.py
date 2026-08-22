import secrets
import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from api.models.persons import Person


def _new_token() -> str:
    """A fresh opaque bearer token (~256 bits, URL-safe) — used for both the
    SMS ingest token and the MCP token, which are unrelated secrets that
    happen to share a shape."""
    return secrets.token_urlsafe(32)


async def get_or_create_default(session: AsyncSession, name: str) -> Person:
    result = await session.execute(select(Person).limit(1))
    person = result.scalar_one_or_none()
    if person is None:
        person = Person(id=uuid.uuid4(), name=name)
        session.add(person)
        await session.commit()
        await session.refresh(person)
    return person


async def list_persons(session: AsyncSession) -> list[Person]:
    result = await session.execute(select(Person))
    return list(result.scalars())


async def create_person(session: AsyncSession, name: str) -> Person:
    person = Person(id=uuid.uuid4(), name=name)
    session.add(person)
    await session.commit()
    await session.refresh(person)
    return person


# ── SMS ingest token ──────────────────────────────────────────────────────────


async def get_by_sms_token(session: AsyncSession, token: str) -> Person | None:
    """Resolve an SMS ingest token → person. Returns None for unknown/blank tokens."""
    if not token:
        return None
    result = await session.execute(
        select(Person).where(Person.sms_ingest_token == token)
    )
    return result.scalar_one_or_none()


async def ensure_sms_token(session: AsyncSession, person_id: uuid.UUID) -> str:
    """Return the person's SMS ingest token, minting one on first use."""
    person = await session.get(Person, person_id)
    if person is None:
        raise ValueError(f"person {person_id} not found")
    if not person.sms_ingest_token:
        person.sms_ingest_token = _new_token()
        await session.commit()
    return person.sms_ingest_token


async def rotate_sms_token(session: AsyncSession, person_id: uuid.UUID) -> str:
    """Replace the person's SMS ingest token with a fresh one (old key stops working)."""
    person = await session.get(Person, person_id)
    if person is None:
        raise ValueError(f"person {person_id} not found")
    person.sms_ingest_token = _new_token()
    await session.commit()
    return person.sms_ingest_token


# ── MCP token ──────────────────────────────────────────────────────────────────


async def get_by_mcp_token(session: AsyncSession, token: str) -> Person | None:
    """Resolve an MCP bearer token → person. Returns None for unknown/blank tokens."""
    if not token:
        return None
    result = await session.execute(select(Person).where(Person.mcp_token == token))
    return result.scalar_one_or_none()


async def ensure_mcp_token(session: AsyncSession, person_id: uuid.UUID) -> str:
    """Return the person's MCP token, minting one on first use."""
    person = await session.get(Person, person_id)
    if person is None:
        raise ValueError(f"person {person_id} not found")
    if not person.mcp_token:
        person.mcp_token = _new_token()
        await session.commit()
    return person.mcp_token


async def rotate_mcp_token(session: AsyncSession, person_id: uuid.UUID) -> str:
    """Replace the person's MCP token with a fresh one (old key stops working)."""
    person = await session.get(Person, person_id)
    if person is None:
        raise ValueError(f"person {person_id} not found")
    person.mcp_token = _new_token()
    await session.commit()
    return person.mcp_token
