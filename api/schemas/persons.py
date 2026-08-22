from uuid import UUID
from pydantic import BaseModel


class PersonRead(BaseModel):
    model_config = {"from_attributes": True}
    id:        UUID
    name:      str
    email:     str | None = None
    role:      str = "user"
    is_active: bool = True


class PersonCreate(BaseModel):
    name: str
