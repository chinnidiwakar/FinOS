from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class StatementDocumentRead(BaseModel):
    id: UUID
    filename: str
    source: str
    content_type: str | None = None
    file_size: int
    sha256: str
    statement_period: str | None = None
    parser_name: str | None = None
    parser_label: str | None = None
    status: str
    error: str | None = None
    inserted: int = 0
    skipped: int = 0
    holding_id: UUID | None = None
    holding_nickname: str | None = None
    created_at: datetime
    updated_at: datetime


class AssignStatementRequest(BaseModel):
    holding_id: UUID
    password: str | None = None


class CsvProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    mapping: dict
    date_format: str = "YYYY-MM-DD"
    amount_mode: str = "signed"


class CsvProfileRead(BaseModel):
    id: UUID
    name: str
    mapping: dict
    date_format: str
    amount_mode: str
    created_at: datetime
    updated_at: datetime
